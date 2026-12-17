#!/usr/bin/env python3
"""Attribute jpower samples to marker windows.

    python3 analyze.py run.csv markers.txt [--rail VDD_IN] [--idle-mw 4200]

Prints, per label: window count, mean latency, mean energy per window on the
chosen rail (trapezoid integration of the samples inside each window), and the
same minus an idle baseline if --idle-mw is given (take it from jpower's
summary JSON, rails.<rail>.idle_mw).
Standard library only, so it runs on a stock Jetson image.
"""
import argparse
import csv
import math
import statistics as st
import sys
from collections import defaultdict


def load_samples(path, rail):
    t, p = [], []
    with open(path) as f:
        r = csv.DictReader(f)
        col = f"{rail}_mW"
        if not r.fieldnames or "t_mono_s" not in r.fieldnames:
            raise ValueError("missing t_mono_s")
        if col not in r.fieldnames:
            rails = [c[:-3] for c in r.fieldnames if c.endswith("_mW")]
            raise ValueError(f"rail {rail!r} not in CSV, have {rails}")
        for row in r:
            ts, mw = float(row["t_mono_s"] or "nan"), float(row[col] or "nan")
            if not math.isfinite(ts) or not math.isfinite(mw) or mw < 0 or (t and ts <= t[-1]):
                raise ValueError(f"invalid power or timestamp at row {r.line_num}")
            t.append(ts)
            p.append(mw)
    if len(t) < 2:
        raise ValueError("need at least two power samples")
    return t, p


def load_windows(path):
    open_w, out = {}, []
    with open(path) as f:
        for line in f:
            parts = line.split(maxsplit=2)
            if not parts or line.lstrip().startswith("#"):
                continue
            if len(parts) < 3:
                raise ValueError("malformed marker")
            ts, kind, label = float(parts[0]), parts[1], parts[2].strip()
            if not math.isfinite(ts) or not label:
                raise ValueError("invalid marker")
            if kind == "begin" and label not in open_w:
                open_w[label] = ts
            elif kind == "end" and label in open_w and ts > open_w[label]:
                out.append((label, open_w.pop(label), ts))
            else:
                raise ValueError(f"unpaired or reversed marker: {label}")
    if open_w or not out:
        raise ValueError("incomplete or empty markers")
    return out


def interp(t, p, x):
    # linear interpolation of power at time x (t sorted)
    lo, hi = 0, len(t) - 1
    if x <= t[0]:
        return p[0]
    if x >= t[-1]:
        return p[-1]
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if t[mid] <= x:
            lo = mid
        else:
            hi = mid
    w = (x - t[lo]) / (t[hi] - t[lo])
    return p[lo] + w * (p[hi] - p[lo])


def energy_j(t, p, a, b):
    if not t[0] <= a < b <= t[-1]:
        raise ValueError("marker window outside sampled interval or reversed")
    pts = [(a, interp(t, p, a))] + [(ti, pi) for ti, pi in zip(t, p) if a < ti < b] + [(b, interp(t, p, b))]
    return sum((pts[i + 1][0] - pts[i][0]) * (pts[i + 1][1] + pts[i][1]) / 2 for i in range(len(pts) - 1)) / 1000.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("markers")
    ap.add_argument("--rail", default="VDD_IN")
    ap.add_argument("--idle-mw", type=float, default=None)
    a = ap.parse_args()

    t, p = load_samples(a.csv, a.rail)
    groups = defaultdict(list)
    for label, b, e in load_windows(a.markers):
        groups[label].append((e - b, energy_j(t, p, b, e)))

    print(f"rail {a.rail}")
    for label, ws in groups.items():
        lat = [w[0] for w in ws]
        en = [w[1] for w in ws]
        line = (f"{label}: n={len(ws)} latency_ms={1000*st.mean(lat):.2f} "
                f"energy_mJ={1000*st.mean(en):.2f}")
        if len(en) > 1:
            line += f" (sd {1000*st.stdev(en):.2f})"
        if a.idle_mw is not None:
            above = [e - a.idle_mw / 1000.0 * l for e, l in zip(en, lat)]
            line += f" above_idle_mJ={1000*st.mean(above):.2f}"
        if min(lat) < 0.1:
            line += "  [warning: windows under 100 ms; group more inferences per window]"
        print(line)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
