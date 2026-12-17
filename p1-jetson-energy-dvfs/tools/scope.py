#!/usr/bin/env python3
"""Live jpower scope or bounded-memory CSV replay. No third-party packages."""
import argparse
import csv
import math
from collections import deque
from contextlib import contextmanager
from pathlib import Path
import subprocess
import sys
import time

from terminal import paint, screen

ROOT = Path(__file__).resolve().parents[1]


class Scope:
    def __init__(self, interval):
        self.interval = interval
        self.count = self.gaps = 0
        self.first = self.last = None
        self.max_dt = 0
        self.rails = {}
        self.clocks = {}

    def feed(self, row):
        ts = float(row["t_mono_s"])
        if not math.isfinite(ts) or (self.last is not None and ts <= self.last):
            raise ValueError("timestamps must increase strictly")
        if self.first is None:
            self.first = self.last = ts
            self.rails = {k[:-3]: deque(maxlen=66) for k in row if k.endswith("_mW")}
            if not self.rails:
                raise ValueError("no power rails")
            self.energy = dict.fromkeys(self.rails, 0.)
            self.peak = dict.fromkeys(self.rails, 0.)
        dt = ts - self.last
        self.max_dt = max(self.max_dt, dt)
        if dt > self.interval * 1.5:
            self.gaps += 1
        for name, history in self.rails.items():
            watts = float(row[name + "_mW"] or "nan") / 1000
            if not math.isfinite(watts) or watts < 0:
                raise ValueError(f"invalid {name} at sample {self.count + 1}")
            if history:
                self.energy[name] += (history[-1] + watts) * dt / 2
            history.append(watts)
            self.peak[name] = max(self.peak[name], watts)
        for k, value in row.items():
            for suffix, scale in (("_khz", 1e3), ("_hz", 1e6), ("_permille", 10)):
                if k.endswith(suffix):
                    n = float(value or "nan")
                    self.clocks[k[:-len(suffix)]] = ("--" if n < 0 or not math.isfinite(n)
                                                      else f"{n/scale:.0f}" + ("%" if scale == 10 else "MHz"))
        self.count += 1
        self.last = ts

    def lines(self, mode, selected=0):
        duration = self.last - self.first
        name = list(self.rails)[selected % len(self.rails)]
        points = self.rails[name]
        low, high = min(points), max(points)
        out = [f"ORIN   /   POWER SCOPE                         {mode:>22}",
               f"{duration:7.2f} s   {self.count:6} samples   max dt {1000*self.max_dt:6.1f} ms   gaps {self.gaps}",
               "", "  RAIL                 NOW W     AVERAGE W    PEAK W     ENERGY J"]
        for k, history in self.rails.items():
            avg = self.energy[k] / duration if duration else history[-1]
            out.append(f"{'>' if k == name else ' '} {k:18} {history[-1]:8.3f} {avg:12.3f} "
                       f"{self.peak[k]:9.3f} {self.energy[k]:12.3f}")
        out += ["", f"> {name}   /   last {len(points)} samples   /   {low:.2f} to {high:.2f} W"]
        levels = [round(4 * (v - low) / (high - low)) if high != low else 2 for v in points]
        for y in range(4, -1, -1):
            out.append("  |" + "".join("*" if n == y else ":" if n > y else " " for n in levels))
        labels = [f"{k} {v}" for k, v in self.clocks.items()]
        out.extend("  " + "   ".join(labels[i:i+3]) for i in range(0, len(labels), 3))
        out += ["! Gap > 1.5 periods. Energy interpolates across gaps." if self.gaps else
                "  VDD_IN includes subrails. Energy integrates actual timestamps.",
                "> N next rail    SPACE freeze display    Q quit"]
        return out


@contextmanager
def source(args):
    if not args.live:
        with args.csv.open(newline="") as f:
            yield f
        return
    cmd = [str(ROOT / "sampler/jpower"), "-i", str(args.interval), "-o", "/dev/stdout"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, stderr=subprocess.PIPE) as proc:
        try:
            yield proc.stdout
            if proc.poll() is not None and proc.returncode:
                    raise ValueError(proc.stderr.read().strip() or "jpower failed")
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--live", action="store_true", help="start the Linux sampler")
    inputs.add_argument("--csv", type=Path, default=ROOT / "test/wafer.csv")
    parser.add_argument("--interval", type=int, default=50, help="nominal period in ms")
    parser.add_argument("--once", action="store_true", help="print summary and exit")
    args = parser.parse_args()
    if not 1 <= args.interval <= 1000:
        parser.error("interval must be 1..1000 ms")
    scope = Scope(args.interval / 1000)
    mode = "LIVE" if args.live else "REPLAY"
    with source(args) as stream:
        rows = csv.DictReader(stream)
        if args.once or not (sys.stdin.isatty() and sys.stdout.isatty()):
            for row in rows:
                scope.feed(row)
                if args.live and scope.count >= 21:
                    break
            if not scope.count:
                raise ValueError("no samples, check jpower --list and CSV path")
            print("\n".join(scope.lines(mode)[:-1]))
            return
        selected, frozen, last_draw = 0, False, 0
        with screen() as key:
            for row in rows:
                scope.feed(row)
                if time.monotonic() - last_draw >= 0.08 and not frozen:
                    paint(scope.lines(mode, selected))
                    last_draw = time.monotonic()
                pressed = key(0 if args.live else scope.interval)
                if pressed == "q":
                    return
                if pressed == "n":
                    selected += 1
                if pressed == " ":
                    frozen = not frozen
                    if frozen:
                        paint(scope.lines(mode + " / FROZEN", selected))
                while frozen and not args.live:
                    pressed = key(0.1)
                    if pressed == "q":
                        return
                    if pressed == " ":
                        frozen = False
            if not scope.count or args.live:
                raise ValueError("sampler ended, check jpower --list or input file")
            while True:
                paint(scope.lines("REPLAY / END", selected))
                pressed = key(0.2)
                if pressed == "q":
                    return
                if pressed == "n":
                    selected += 1


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"scope: {exc}")
