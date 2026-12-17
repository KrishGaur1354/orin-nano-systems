#!/usr/bin/env python3
"""Summarize a paced_matrix.sh results folder.

    python3 summarize_paced.py results/<stamp> [--rail VDD_IN]

For each run the energy is integrated over the "steady" marker window only
(warm-up and engine load excluded). All governors process the same number of
frames per second, so mean power in that window (and mJ per frame = power / fps)
is the fair comparison. Idle-subtracted energy is shown too, but each governor's
idle baseline is measured under that governor, so do not compare it across rows.
Reports mean +- sample stdev over repeats.
"""
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from analyze import energy_j, load_samples, load_windows  # noqa: E402


def clock_means(csvp, b, e):
    """Mean of every clock/load column of the jpower CSV inside [b, e]."""
    import csv
    sums, n = {}, 0
    with open(csvp) as f:
        for row in csv.DictReader(f):
            if not (b <= float(row["t_mono_s"]) <= e):
                continue
            n += 1
            for k, v in row.items():
                if k.endswith(("_khz", "_hz", "_permille")):
                    sums[k] = sums.get(k, 0.0) + float(v)
    return {k: v / n for k, v in sums.items()} if n else {}


def deepest_idle(x):
    """(residency %, entries per s per cpu) of the deepest cpuidle state in the window."""
    d = x.get("idle")
    if not d:
        return float("nan"), float("nan")
    s = d[max(d, key=lambda n: d[n]["idx"])]
    return 100 * s["residency_frac"], s["entries_per_s_per_cpu"]


def ms(xs):
    return (st.mean(xs), st.stdev(xs) if len(xs) > 1 else 0.0)


def main():
    out = Path(sys.argv[1])
    rail = sys.argv[sys.argv.index("--rail") + 1] if "--rail" in sys.argv else "VDD_IN"
    rows = defaultdict(list)
    for js in sorted(out.glob("*-*.json")):
        if js.name.endswith(".run.json"):
            continue
        tag = js.stem
        run = out / f"{tag}.run.json"
        mk = out / f"{tag}.markers.txt"
        csvp = out / f"{tag}.csv"
        if not (run.exists() and mk.exists() and csvp.exists()):
            sys.exit(f"{tag}: incomplete run (need summary, markers and samples)")
        gov = tag.rsplit("-", 1)[0]
        j = json.loads(js.read_text())
        if j.get("exit_status") != 0 or j["rails"][rail].get("energy_j") is None:
            sys.exit(f"{tag}: failed workload or invalid rail")
        r = json.loads(run.read_text())
        t, p = load_samples(csvp, rail)
        win = [w for w in load_windows(mk) if w[0] == "steady"]
        if len(win) != 1:
            sys.exit(f"{tag}: expected exactly one steady interval")
        _, b, e = win[0]
        en = energy_j(t, p, b, e)
        dur = e - b
        idle_mw = j["rails"][rail].get("idle_mw", float("nan"))
        rows[gov].append({
            "p_mw": 1000 * en / dur, "mj_frame": 1000 * en / r["frames"],
            "above_mj_frame": 1000 * (en - idle_mw / 1000 * dur) / r["frames"],
            "p99": r["lat_ms"]["p99"], "mean_lat": r["lat_ms"]["mean"],
            "miss": r["deadline_misses"], "frames": r["frames"], "dur": dur,
            "late": j.get("late_samples", 0), "over": r.get("overloaded", None),
            "fps": r.get("fps_achieved", float("nan")),
            "idle": r.get("cpuidle"),
            "clk": clock_means(csvp, b, e),
        })
    print(f"rail {rail}   (mean +- stdev over repeats; energy over the 'steady' window only)")
    hdr = f"{'governor@fps':<18}{'reps':>5}{'win_s':>8}{'fps_real':>9}{'sat':>5}{'power_mW':>16}{'mJ/frame':>16}{'above_idle_mJ/f':>18}{'lat_mean_ms':>13}{'lat_p99_ms':>12}{'misses':>8}{'deep%':>7}{'deep/s':>8}"
    print(hdr)
    def key(item):
        name, _, f = item[0].partition("@")
        return (float(f) if f else 0.0, name)
    for gov, rs in sorted(rows.items(), key=key):
        g = lambda k: ms([x[k] for x in rs])
        pw, mj, ab = g("p_mw"), g("mj_frame"), g("above_mj_frame")
        print(f"{gov:<18}{len(rs):>5}{st.mean(x['dur'] for x in rs):>8.1f}{st.mean(x['fps'] for x in rs):>9.1f}{('YES' if any(x['over'] for x in rs) else ('?' if any(x['over'] is None for x in rs) else '-')):>5}"
              f"{pw[0]:>10.0f}+-{pw[1]:<4.0f}{mj[0]:>10.2f}+-{mj[1]:<4.2f}{ab[0]:>12.2f}+-{ab[1]:<4.2f}"
              f"{g('mean_lat')[0]:>13.2f}{g('p99')[0]:>12.2f}{sum(x['miss'] for x in rs):>8}"
              f"{st.mean(deepest_idle(x)[0] for x in rs):>7.1f}{st.mean(deepest_idle(x)[1] for x in rs):>8.1f}")
    print("deep%/deep/s: deepest cpuidle state (c7), residency % and entries per s per CPU, over the steady window only")
    print("\nmean clocks / GPU load inside the steady window (mean over repeats)")
    cols = sorted({k for rs in rows.values() for x in rs for k in x["clk"]})
    short = {"cpu_policy0_khz": "cpu0_MHz", "cpu_policy4_khz": "cpu4_MHz", "gpu_17000000.gpu_hz": "gpu_MHz",
             "gpu_load_permille": "gpu_load%", "emc_hz": "emc_MHz"}
    scale = {"cpu_policy0_khz": 1e3, "cpu_policy4_khz": 1e3, "gpu_17000000.gpu_hz": 1e6,
             "gpu_load_permille": 10.0, "emc_hz": 1e6}
    print(f"{'governor@fps':<18}" + "".join(f"{short.get(c, c):>12}" for c in cols))
    for gov, rs in sorted(rows.items(), key=key):
        print(f"{gov:<18}" + "".join(
            f"{st.mean(x['clk'][c] for x in rs if c in x['clk']) / scale.get(c, 1):>12.1f}" for c in cols))
    if any(x["over"] for rs in rows.values() for x in rs):
        print("sat=YES: the setup could not keep the target rate; its window runs to the real finish "
              "(fps_real < target), so mJ/frame is still energy / frames but the deadline was not met.")
    if any(x["over"] is None for rs in rows.values() for x in rs):
        print("sat=?: run predates overload tracking; mJ/frame is wrong if misses are ~all frames.")
    late = sum(x["late"] for rs in rows.values() for x in rs)
    if late:
        print(f"note: {late} late jpower samples across all runs")


if __name__ == "__main__":
    main()
