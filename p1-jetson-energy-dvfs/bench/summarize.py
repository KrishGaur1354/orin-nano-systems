#!/usr/bin/env python3
"""Summarize a run_matrix.sh results folder.

    python3 summarize.py results/<stamp> <iterations> [--rail VDD_IN]

Per governor (mean over reps): run time, energy on the rail, energy above the
idle baseline, TensorRT throughput, and an estimate of energy per inference
(average power above idle divided by throughput). The whole-run numbers include
engine loading and warm-up; use tools/markers.py for exact per-inference windows.
"""
import json
import re
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path


def main():
    out = Path(sys.argv[1])
    rail = sys.argv[sys.argv.index("--rail") + 1] if "--rail" in sys.argv else "VDD_IN"
    rows = defaultdict(list)
    for js in sorted(out.glob("*-*.json")):
        gov = js.stem.rsplit("-", 1)[0]
        d = json.loads(js.read_text())
        r = d["rails"].get(rail)
        if r is None:
            sys.exit(f"rail {rail} not found; have {list(d['rails'])}")
        if d.get("exit_status") != 0 or r.get("energy_j") is None:
            sys.exit(f"{js.name}: failed workload or invalid rail")
        log = js.with_suffix("").as_posix() + ".trtexec.log"
        qps = None
        try:
            m = re.search(r"Throughput:\s*([\d.]+)\s*qps", Path(log).read_text())
            qps = float(m.group(1)) if m else None
        except FileNotFoundError:
            pass
        above_w = (r.get("energy_above_idle_j", r["energy_j"])) / d["duration_s"]
        rows[gov].append({
            "dur": d["duration_s"], "e": r["energy_j"],
            "above": r.get("energy_above_idle_j", float("nan")),
            "qps": qps, "mj_per_inf": 1000 * above_w / qps if qps else float("nan"),
        })
    print(f"rail {rail}")
    print(f"{'governor':<12}{'reps':>5}{'time_s':>9}{'energy_J':>10}{'above_idle_J':>14}{'qps':>9}{'mJ/inf':>9}")
    for gov, rs in rows.items():
        m = lambda k: st.mean(x[k] for x in rs if x[k] is not None)
        print(f"{gov:<12}{len(rs):>5}{m('dur'):>9.2f}{m('e'):>10.2f}{m('above'):>14.2f}"
              f"{m('qps') if any(x['qps'] for x in rs) else float('nan'):>9.1f}{m('mj_per_inf'):>9.2f}")


if __name__ == "__main__":
    main()
