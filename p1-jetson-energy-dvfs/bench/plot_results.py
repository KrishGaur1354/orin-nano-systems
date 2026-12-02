#!/usr/bin/env python3
"""Figures for the README, drawn from the committed text summaries only.

    python3 bench/plot_results.py [--out docs/img]

Needs matplotlib. Reads results-summary/paced-20261127-134121 (30-120 fps, valid) and
results-summary/paced-20261127-155654 (150/200 fps; only the per-frame compute time is used,
because that is valid even when a setup falls behind; its mJ/frame is not).
Writes a light and a dark PNG per figure. Colours are fixed per setup across all figures.
"""
import argparse
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RUN_SWEEP = ROOT / "results-summary" / "paced-20261127-134121" / "summary.txt"
RUN_HIGH = ROOT / "results-summary" / "paced-20261127-155654" / "summary.txt"

# draw order = legend order. schedutil is the stock baseline, drawn in neutral gray.
SETUPS = [
    ("inferboost_floor", "min frequency (inferboost floor)"),
    ("inferboost", "inferboost, boost per frame"),
    ("performance", "performance"),
    ("schedutil", "schedutil (baseline)"),
]
THEMES = {
    "light": dict(surface="#fcfcfb", ink="#0b0b0b", ink2="#52514e", muted="#898781", grid="#e1e0d9",
                  axis="#c3c2b7", series={"inferboost_floor": "#2a78d6", "inferboost": "#eb6834",
                                          "performance": "#1baf7a", "schedutil": "#898781"}),
    "dark": dict(surface="#1a1a19", ink="#ffffff", ink2="#c3c2b7", muted="#898781", grid="#2c2c2a",
                 axis="#383835", series={"inferboost_floor": "#3987e5", "inferboost": "#d95926",
                                         "performance": "#199e70", "schedutil": "#898781"}),
}


def parse(path):
    """{(setup, fps): dict(power_mw, mj, lat_mean, lat_p99, misses)} from a summarize_paced table."""
    out = {}
    for line in path.read_text().splitlines():
        m = re.match(r"^(\w+)@(\d+)\s", line)
        if not m:
            continue
        parts = line.split()
        pm = [i for i, p in enumerate(parts) if "+-" in p]
        if len(pm) < 3:
            continue
        num = lambda s: float(s.split("+-")[0])
        out[(m.group(1), int(m.group(2)))] = dict(
            power_mw=num(parts[pm[0]]), mj=num(parts[pm[1]]),
            lat_mean=float(parts[pm[2] + 1]), lat_p99=float(parts[pm[2] + 2]), misses=int(parts[pm[2] + 3]))
    return out


def style(ax, t):
    ax.set_facecolor(t["surface"])
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(t["axis"])
        ax.spines[s].set_linewidth(1)
    ax.tick_params(colors=t["ink2"], labelsize=10, length=0, pad=6)
    ax.grid(axis="y", color=t["grid"], linewidth=1, linestyle="-")
    ax.set_axisbelow(True)


def new_fig(t, title, subtitle):
    fig, ax = plt.subplots(figsize=(8.4, 4.6), dpi=200)
    fig.patch.set_facecolor(t["surface"])
    style(ax, t)
    fig.text(0.075, 0.955, title, color=t["ink"], fontsize=13, fontweight="bold", ha="left", va="top")
    fig.text(0.075, 0.895, subtitle, color=t["ink2"], fontsize=9.5, ha="left", va="top")
    return fig, ax


def legend(fig, ax, t, handles_labels, ncol=2, y=0.015):
    h, l = handles_labels
    leg = fig.legend(h, l, loc="lower left", bbox_to_anchor=(0.07, y), ncol=ncol, frameon=False,
                     fontsize=9.5, handlelength=1.4, columnspacing=1.8, labelcolor=t["ink2"])
    return leg


def fig_energy(data, t, out):
    fps = [30, 60, 90, 120]
    names = ["inferboost_floor", "inferboost", "performance"]
    labels = dict(SETUPS)
    fig, ax = new_fig(t, "Energy per frame relative to schedutil",
                      "Paced ResNet-50 INT8+FP16 on Jetson Orin Nano, 60 s windows, 3 repeats. Below zero is better.")
    w, gap = 0.16, 0.012
    handles = []
    for j, n in enumerate(names):
        xs, ys = [], []
        for i, f in enumerate(fps):
            base = data[("schedutil", f)]["mj"]
            xs.append(i + (j - 1) * (w + gap))
            ys.append((data[(n, f)]["mj"] / base - 1) * 100)
        bars = ax.bar(xs, ys, width=w, color=t["series"][n], linewidth=0, zorder=3)
        handles.append(bars[0])
        # label the story (the floor, every rate) and the worst case (boost at 120 fps)
        for i, (x, y) in enumerate(zip(xs, ys)):
            if n == "inferboost_floor" or (n == "inferboost" and fps[i] == 120):
                ax.text(x, y + (-0.28 if y < 0 else 0.28), f"{y:+.1f}%", ha="center",
                        va="top" if y < 0 else "bottom", color=t["ink"], fontsize=9)
    ax.axhline(0, color=t["axis"], linewidth=1.5, zorder=4)
    ax.set_xticks(range(len(fps)))
    ax.set_xticklabels([f"{f} fps" for f in fps])
    ax.set_ylim(-6.6, 6.6)
    ax.set_yticks([-6, -4, -2, 0, 2, 4, 6])
    ax.set_yticklabels([f"{v:+d}%" if v else "0" for v in [-6, -4, -2, 0, 2, 4, 6]])
    legend(fig, ax, t, (handles, [labels[n] for n in names]), ncol=3)
    fig.subplots_adjust(left=0.075, right=0.975, top=0.80, bottom=0.2)
    fig.savefig(out, facecolor=t["surface"])
    plt.close(fig)


def fig_power(data, t, out):
    fps = [30, 60, 90, 120]
    fig, ax = new_fig(t, "Mean VDD_IN power while running the paced loop",
                      "Same workload and frame rate for every setup, so power is the fair comparison. Lower is better.")
    handles = []
    for n, lab in SETUPS:
        ys = [data[(n, f)]["power_mw"] / 1000 for f in fps]
        ln, = ax.plot(fps, ys, color=t["series"][n], linewidth=2, solid_capstyle="round", zorder=3,
                      marker="o", markersize=8, markeredgecolor=t["surface"], markeredgewidth=2)
        handles.append(ln)
    ends = {n: data[(n, 120)]["power_mw"] / 1000 for n, _ in SETUPS}
    nudge = {"inferboost": 0.08, "performance": -0.08}
    for n, lab in SETUPS:
        ax.text(121.5, ends[n] + nudge.get(n, 0), f"{ends[n]:.2f} W", color=t["ink"], fontsize=9, va="center")
    ax.set_xlim(25, 133)
    ax.set_xticks(fps)
    ax.set_xticklabels([f"{f} fps" for f in fps])
    ax.set_ylim(5.0, 7.0)
    ax.set_yticks([5.0, 5.5, 6.0, 6.5, 7.0])
    ax.set_yticklabels([f"{v:.1f} W" for v in [5.0, 5.5, 6.0, 6.5, 7.0]])
    legend(fig, ax, t, (handles, [lab for _, lab in SETUPS]), ncol=2)
    fig.subplots_adjust(left=0.085, right=0.975, top=0.80, bottom=0.25)
    fig.savefig(out, facecolor=t["surface"])
    plt.close(fig)


def fig_deadline(data, t, out):
    fps = [60, 90, 120, 150, 200]
    fig, ax = new_fig(t, "Time left before each frame's deadline",
                      "Deadline minus measured frame time; below zero the frame is late.\n"
                      "The inferboost-with-boost and performance lines nearly coincide.")
    handles = []
    for n, lab in SETUPS:
        ys = [1000 / f - data[(n, f)]["lat_mean"] for f in fps]
        ln, = ax.plot(fps, ys, color=t["series"][n], linewidth=2, solid_capstyle="round", zorder=3,
                      marker="o", markersize=8, markeredgecolor=t["surface"], markeredgewidth=2)
        handles.append(ln)
    ax.axhline(0, color=t["ink"], linewidth=1.5, zorder=2)
    ax.text(57, 0.35, "on time", color=t["ink2"], fontsize=9.5, ha="left", va="bottom")
    ax.text(57, -0.35, "late", color=t["ink2"], fontsize=9.5, ha="left", va="top")
    ax.set_xticks(fps)
    ax.set_xticklabels([f"{f} fps" for f in fps])
    ax.set_xlim(55, 206)
    ax.set_ylim(-4, 12)
    ax.set_yticks([-4, 0, 4, 8, 12])
    ax.set_yticklabels([f"{v:+d} ms" if v else "0" for v in [-4, 0, 4, 8, 12]])
    legend(fig, ax, t, (handles, [lab for _, lab in SETUPS]), ncol=2)
    fig.subplots_adjust(left=0.085, right=0.975, top=0.77, bottom=0.25)
    fig.savefig(out, facecolor=t["surface"])
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs" / "img"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    sweep, high = parse(RUN_SWEEP), parse(RUN_HIGH)
    merged = dict(sweep)
    for k, v in high.items():
        if k[1] in (150, 200):
            merged[k] = v
    for mode, t in THEMES.items():
        fig_energy(sweep, t, out / f"energy_vs_schedutil-{mode}.png")
        fig_power(sweep, t, out / f"power-{mode}.png")
        fig_deadline(merged, t, out / f"deadline-{mode}.png")
    print(f"wrote {len(THEMES) * 3} figures to {out}")


if __name__ == "__main__":
    main()
