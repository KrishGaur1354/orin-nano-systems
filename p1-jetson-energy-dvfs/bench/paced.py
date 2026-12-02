#!/usr/bin/env python3
"""Paced, camera-style inference loop for the governor comparison.

Every 1/fps seconds one "frame" is processed: CPU preprocessing (crop, downscale,
normalise, HWC->CHW), host-to-device copy, TensorRT inference, device-to-host copy,
CPU postprocessing (argmax). Then the process sleeps until the next frame deadline,
so the CPU is genuinely idle in the gaps. This is the workload where a low
floor frequency can save energy; a flat-out loop cannot show that.

    sudo ~/venvs/lt2m/bin/python paced.py ENGINE --fps 30 --duration 60 \
         [--boost] [--out run.json]

Timing and energy windows
  * warm-up frames (paced, not timed) come first
  * one marker window "steady" brackets the timed section; jpower reports the
    energy for exactly that window (JPOWER_MARKERS must point at a file)
  * --boost sets the inferboost parameter to 1 for the compute part of each frame
    and back to 0 for the gap (needs root; the module must be loaded)

Timestamps are time.monotonic(), the same clock jpower uses.
"""
import argparse
import json
import os
import re
import statistics as st
import sys
import time

import numpy as np
import torch

sys.path.append("/usr/lib/python3.10/dist-packages")  # JetPack's tensorrt; appended so venv numpy wins
import tensorrt as trt  # noqa: E402

BOOST_PARAM = "/sys/module/inferboost/parameters/boost"


class Engine:
    def __init__(self, path):
        rt = trt.Runtime(trt.Logger(trt.Logger.WARNING))
        with open(path, "rb") as f:
            self.eng = rt.deserialize_cuda_engine(f.read())
        self.ctx = self.eng.create_execution_context()
        self.stream = torch.cuda.Stream()
        self.bufs = {}
        for i in range(self.eng.num_io_tensors):
            name = self.eng.get_tensor_name(i)
            shape = tuple(self.eng.get_tensor_shape(name))
            if -1 in shape:
                raise SystemExit(f"dynamic shape on {name}: {shape}; build a fixed-shape engine")
            dt = trt.nptype(self.eng.get_tensor_dtype(name))
            tdt = {np.float32: torch.float32, np.float16: torch.float16}.get(dt)
            if tdt is None:
                raise SystemExit(f"unsupported tensor dtype {dt} for {name}")
            t = torch.zeros(shape, dtype=tdt, device="cuda")
            self.bufs[name] = t
            self.ctx.set_tensor_address(name, t.data_ptr())
            if self.eng.get_tensor_mode(name) == trt.TensorIOMode.INPUT:
                self.inp = name
            else:
                self.out = name
        ish = self.bufs[self.inp].shape
        self.in_dtype = self.bufs[self.inp].dtype
        self.hw = int(ish[-1])
        self.pin_in = torch.empty(ish, dtype=self.in_dtype).pin_memory()
        self.pin_out = torch.empty(self.bufs[self.out].shape, dtype=self.bufs[self.out].dtype).pin_memory()

    def infer(self):
        with torch.cuda.stream(self.stream):
            self.bufs[self.inp].copy_(self.pin_in, non_blocking=True)
            self.ctx.execute_async_v3(self.stream.cuda_stream)
            self.pin_out.copy_(self.bufs[self.out], non_blocking=True)
        self.stream.synchronize()


def make_frames(n=8, h=480, w=640, seed=0):
    rng = np.random.default_rng(seed)
    return [rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8) for _ in range(n)]


MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def preprocess(frame, hw, out):
    """Camera frame (480x640x3 u8) -> 1x3xHWxHW float into pinned buffer `out`."""
    h, w, _ = frame.shape
    sq = frame[:, (w - h) // 2:(w - h) // 2 + h]            # centre square crop
    small = sq[::2, ::2][:hw, :hw]                           # 2x downscale, crop to model size
    x = small.astype(np.float32) * (1.0 / 255.0)
    x = (x - MEAN) / STD
    np.copyto(out.numpy()[0], x.transpose(2, 0, 1), casting="same_kind")


def cpuidle_snapshot():
    """{(cpu, state_index): (name, usage, time_us)} from sysfs cpuidle counters."""
    import glob
    snap = {}
    for d in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpuidle/state[0-9]*"):
        m = re.search(r"/cpu(\d+)/cpuidle/state(\d+)$", d)
        cpu, idx = int(m.group(1)), int(m.group(2))
        try:
            vals = [open(f"{d}/{f}").read().strip() for f in ("name", "usage", "time")]
        except OSError:
            continue
        snap[(cpu, idx)] = (vals[0], int(vals[1]), int(vals[2]))
    return snap


def cpuidle_delta(a, b, window_s):
    """Per idle state: entries and residency summed over CPUs between snapshots a and b."""
    out, ncpu = {}, len({c for c, _ in a})
    for key in sorted(a, key=lambda k: (k[1], k[0])):
        if key not in b:
            continue
        name = a[key][0]
        d = out.setdefault(name, {"idx": key[1], "entries": 0, "time_s": 0.0, "per_cpu_entries": {}})
        d["entries"] += b[key][1] - a[key][1]
        d["time_s"] += (b[key][2] - a[key][2]) / 1e6
        d["per_cpu_entries"][key[0]] = b[key][1] - a[key][1]
    for d in out.values():
        d["residency_frac"] = d["time_s"] / (window_s * ncpu) if window_s > 0 and ncpu else float("nan")
        d["entries_per_s_per_cpu"] = d["entries"] / (window_s * ncpu) if window_s > 0 and ncpu else float("nan")
    return out


def sleep_until(deadline):
    d = deadline - time.monotonic()
    if d > 0:
        time.sleep(d)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("engine")
    ap.add_argument("--fps", type=float, default=30.0)
    ap.add_argument("--duration", type=float, default=60.0, help="timed seconds")
    ap.add_argument("--warmup", type=float, default=5.0, help="paced warm-up seconds (not timed)")
    ap.add_argument("--boost", action="store_true", help="toggle inferboost per frame")
    ap.add_argument("--out", default=None)
    ap.add_argument("--trace", action="store_true",
                    help="write frame/boost markers to ftrace trace_marker (root; use only on a dedicated, unmeasured run)")
    ap.add_argument("--stamps-out", default=None, help="write per-frame monotonic stamps (on/frame/off begin+end) as JSON")
    a = ap.parse_args()

    eng = Engine(a.engine)
    frames = make_frames()
    period = 1.0 / a.fps
    boost = open(BOOST_PARAM, "w", buffering=1) if a.boost else None
    mpath = os.environ.get("JPOWER_MARKERS")
    mf = open(mpath, "a", buffering=1) if mpath else None

    def set_boost(on):
        if boost:
            boost.seek(0)
            boost.write("1\n" if on else "0\n")

    tm = None
    if a.trace:
        for tp in ("/sys/kernel/tracing/trace_marker", "/sys/kernel/debug/tracing/trace_marker"):
            if os.path.exists(tp):
                tm = os.open(tp, os.O_WRONLY)
                break
        if tm is None:
            raise SystemExit("--trace: no trace_marker found (run as root, tracefs mounted?)")
    stamps = [] if (a.trace or a.stamps_out) else None

    def stamp(kind, k):
        t = time.monotonic()
        stamps.append((kind, k, t))
        if tm is not None:
            os.write(tm, f"pb {kind} {k}\n".encode())

    def frame(k):
        if stamps is not None:
            stamp("on_begin", k)
        set_boost(True)
        if stamps is not None:
            stamp("on_end", k)
        t_start = time.monotonic()
        if stamps is not None:
            stamp("frame_begin", k)
        preprocess(frames[k % len(frames)], eng.hw, eng.pin_in)
        eng.infer()
        _ = int(eng.pin_out.float().argmax())                # postprocess
        t_end = time.monotonic()
        if stamps is not None:
            stamp("frame_end", k)
            stamp("off_begin", k)
        set_boost(False)
        if stamps is not None:
            stamp("off_end", k)
        return t_start, t_end

    n_warm = int(a.warmup * a.fps)
    n_main = int(a.duration * a.fps)
    t0 = time.monotonic() + 0.5
    for k in range(n_warm):                                   # warm-up, same pacing
        sleep_until(t0 + k * period)
        frame(k)

    t1 = t0 + n_warm * period
    lat, miss = [], 0
    idle0 = cpuidle_snapshot()
    if mf:
        mf.write(f"{t1:.6f} begin steady\n")
    for k in range(n_main):
        dl = t1 + k * period
        sleep_until(dl)
        s, e = frame(k)
        lat.append((e - s) * 1000.0)
        if e > dl + period:                                   # finished after the next deadline
            miss += 1
    t_done = time.monotonic()                                 # when the last frame actually finished
    t2 = max(t1 + n_main * period, t_done)                    # whole periods, or the real end if we fell behind
    sleep_until(t2)
    idle1 = cpuidle_snapshot()
    if mf:
        mf.write(f"{t2:.6f} end steady\n")
        mf.close()
    if boost:
        set_boost(False)
        boost.close()

    lat_s = sorted(lat)

    def pct(p):
        return lat_s[min(len(lat_s) - 1, int(p / 100 * len(lat_s)))]

    res = {
        "engine": a.engine, "fps_target": a.fps, "frames": n_main, "boost": a.boost,
        "window_s": t2 - t1, "fps_achieved": n_main / (t2 - t1),
        "lat_ms": {"mean": st.mean(lat), "p50": pct(50), "p95": pct(95), "p99": pct(99), "max": lat_s[-1]},
        "deadline_misses": miss,
        "cpuidle": cpuidle_delta(idle0, idle1, t2 - t1),
        "t_begin": t1, "t_end": t2, "t_done": t_done, "overloaded": t_done > t1 + n_main * period + 0.05,
    }
    if a.stamps_out and stamps is not None:
        with open(a.stamps_out, "w") as f:
            json.dump(stamps, f)
    txt = json.dumps(res, indent=1)
    print(txt)
    if a.out:
        with open(a.out, "w") as f:
            f.write(txt + "\n")


if __name__ == "__main__":
    main()
