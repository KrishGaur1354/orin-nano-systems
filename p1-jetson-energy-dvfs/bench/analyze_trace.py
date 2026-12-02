#!/usr/bin/env python3
"""Where does the extra per-frame time of inferboost come from?

    python3 analyze_trace.py trace.txt stamps.json

trace.txt  ftrace output with power:cpu_frequency events and the `pb <kind> <k>`
           trace_marker lines paced.py writes (trace_clock must be `mono`).
stamps.json  paced.py --stamps-out: [kind, k, t_monotonic] for on_begin/on_end
           (boost=1 write), frame_begin/frame_end (the timed frame), off_begin/off_end
           (boost=0 write).

Per frame k it reports
  on-write     time inside the `echo 1 > boost` write (syscall incl. cpufreq update)
  frame        the timed frame (preprocess + inference + postprocess)
  off-write    time inside the `echo 0 > boost` write
  loop         on_begin -> off_end, the real cost of one frame in the loop
  freq-rise    on_begin -> first cpu_frequency event at (near) max on cpu 0
  freq-fall    off_begin -> first cpu_frequency event at (near) min on cpu 0
and states whether the frequency was already at max when the frame began.
Standard library only.
"""
import json
import re
import statistics as st
import sys
from collections import defaultdict

LINE = re.compile(r"\s(\d+\.\d+):\s+(\w+):\s*(.*)$")
FREQ = re.compile(r"state=(\d+)\s+cpu_id=(\d+)")
MARK = re.compile(r"pb\s+(\w+)\s+(\d+)")


def parse_trace(path):
    marks, freq = {}, []
    for line in open(path):
        m = LINE.search(line)
        if not m:
            continue
        ts, ev, rest = float(m.group(1)), m.group(2), m.group(3)
        if ev == "cpu_frequency":
            f = FREQ.search(rest)
            if f:
                freq.append((ts, int(f.group(1)), int(f.group(2))))
        elif ev == "tracing_mark_write":
            k = MARK.search(rest)
            if k:
                marks[(k.group(1), int(k.group(2)))] = ts
    return marks, sorted(freq)


def stats(xs):
    if not xs:
        return "n/a"
    xs = sorted(xs)
    p = lambda q: xs[min(len(xs) - 1, int(q * len(xs)))]
    return f"mean {st.mean(xs):7.3f}  p50 {p(.5):7.3f}  p95 {p(.95):7.3f}  max {xs[-1]:7.3f}  (n={len(xs)})"


def main():
    trace_path, stamps_path = sys.argv[1], sys.argv[2]
    stamps = defaultdict(dict)
    for kind, k, t in json.load(open(stamps_path)):
        stamps[k][kind] = t
    marks, freq = parse_trace(trace_path)
    print(f"trace: {len(marks)} marker lines, {len(freq)} cpu_frequency events")
    if not freq:
        print("NO cpu_frequency events: this cpufreq driver may not emit power:cpu_frequency. "
              "Write/frame/loop timings below still come from the Python stamps.")

    ks = sorted(k for k, d in stamps.items() if len(d) == 6)[20:]          # skip the first frames
    ms = lambda a, b: [(stamps[k][b] - stamps[k][a]) * 1000 for k in ks]
    on, frame, off = ms("on_begin", "on_end"), ms("frame_begin", "frame_end"), ms("off_begin", "off_end")
    loop = ms("on_begin", "off_end")
    print("\nms per frame (Python monotonic stamps)")
    for name, xs in (("on-write ", on), ("frame    ", frame), ("off-write", off), ("loop     ", loop)):
        print(f"  {name} {stats(xs)}")
    gaps = [(stamps[ks[i + 1]]["on_begin"] - stamps[ks[i]]["on_begin"]) * 1000 for i in range(len(ks) - 1)
            if ks[i + 1] == ks[i] + 1]
    print(f"  period    {stats(gaps)}")
    print(f"  loop - frame (cost outside the timed frame): mean {st.mean(loop) - st.mean(frame):.3f} ms")

    cpu0 = [(t, s) for t, s, c in freq if c == 0]
    if cpu0:
        hi, lo = max(s for _, s in cpu0), min(s for _, s in cpu0)
        near_hi, near_lo = hi * 0.95, lo * 1.05
        rise, fall, already = [], [], 0
        for k in ks:
            t_on, t_off, t_fb = stamps[k]["on_begin"], stamps[k]["off_begin"], stamps[k]["frame_begin"]
            before = [s for t, s in cpu0 if t <= t_on]
            if before and before[-1] >= near_hi:
                already += 1
            up = next((t for t, s in cpu0 if t >= t_on and s >= near_hi), None)
            dn = next((t for t, s in cpu0 if t >= t_off and s <= near_lo), None)
            if up is not None and up < t_fb + 0.01:
                rise.append((up - t_on) * 1000)
            if dn is not None and dn < t_off + 0.05:
                fall.append((dn - t_off) * 1000)
        print(f"\ncpu0 frequency events (max seen {hi / 1000:.0f} MHz, min {lo / 1000:.0f} MHz)")
        print(f"  frames that started with cpu0 already at max: {already}/{len(ks)}")
        print(f"  freq-rise after on_begin: {stats(rise)}")
        print(f"  freq-fall after off_begin: {stats(fall)}")
        if rise and on:
            print("\nreading: if freq-rise ~ on-write, the frame waits for the transition inside the write;"
                  " if on-write is small but freq-rise is larger, the frame starts before the clock has risen;"
                  " if loop - frame is large but both are small, the cost is elsewhere (scheduling, the sleep).")


if __name__ == "__main__":
    main()
