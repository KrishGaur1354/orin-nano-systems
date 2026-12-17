#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare the same input on the stock and patched native_sim builds."""
import argparse
import errno
import os
from pathlib import Path
import subprocess
import sys
from typing import NamedTuple

NAMES = ("Ready", "Busy then ready", "Persistent I/O error", "One I/O error", "Stuck busy", "Recovery")
EIO, EFAULT = -errno.EIO, -errno.EFAULT
# Expected (fetch return code, number of status reads).
STOCK = [(0, 1), (0, 2), (EFAULT, 10), (0, 2), (EFAULT, 10), (0, 1)]
PATCHED = [(0, 1), (0, 2), (EIO, 1), (EIO, 1), (EFAULT, 10), (0, 1)]


class Result(NamedTuple):
    rc: int
    polls: int
    reads: int
    mv: int
    ms: int

    def display(self):
        status = "OK" if self.rc == 0 else "-" + errno.errorcode.get(-self.rc, str(-self.rc))
        return f"{status:8} {self.polls:5d} {self.ms:6d}"


def voltage(root=Path("/sys/class/hwmon")):
    for path in sorted(root.glob("hwmon*/in[123]_label")):
        if ((path.parent / "name").read_text().strip() == "ina3221"
                and path.read_text().strip() == "VDD_IN"):
            return int(path.with_name(path.name.replace("_label", "_input")).read_text())
    raise ValueError("no INA3221 VDD_IN channel found. Use --mv 5000 for a synthetic input.")


def run(exe, mv):
    result = subprocess.run([str(exe.resolve())], env=dict(os.environ, VDD_IN_MV=str(mv)),
                            capture_output=True, text=True, timeout=10)
    if result.returncode:
        raise RuntimeError(f"{exe.name} exited {result.returncode}: {result.stderr[-400:]}")
    rows = []
    for line in (result.stdout + "\n" + result.stderr).splitlines():
        if line.startswith("RAIL "):
            idx, *values = map(int, line.split()[1:])
            if idx != len(rows) or len(values) != 5:
                raise ValueError(f"malformed or out-of-order record: {line}")
            rows.append(Result(*values))
    if len(rows) != len(NAMES):
        raise ValueError(f"expected {len(NAMES)} records from {exe.name}, got {len(rows)}")
    return rows


def check(label, rows, expected, mv):
    for name, row, pair in zip(NAMES, rows, expected):
        valid = (row.rc, row.polls) == pair and row.ms >= 0
        if row.rc == 0:
            # Float conversion can truncate by a fraction of a millivolt.
            valid &= row.reads == 1 and abs(row.mv - mv) <= 1
        else:
            valid &= row.reads == 0 and row.mv == -1
        if not valid:
            raise ValueError(f"{label} / {name} unexpected result: {row}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bin-dir", type=Path, default=Path.cwd())
    ap.add_argument("--mv", type=int, help="synthetic voltage in 8 mV increments")
    a = ap.parse_args()
    mv = a.mv if a.mv is not None else voltage()
    if mv <= 0 or mv > 26000 or mv % 8:
        ap.error("voltage must be 8..26000 mV in steps of 8 mV")
    stock = run(a.bin_dir / "rail-stock", mv)
    patched = run(a.bin_dir / "rail-patched", mv)
    print("ZEPHYR   /   INA3221    |    native_sim/native/64    |    I2C emulator")
    print(f"Input   {mv} mV   ({'synthetic' if a.mv is not None else 'Linux hwmon VDD_IN snapshot'})")
    print("\n                       STOCK                     PATCHED")
    print("  SCENARIO             RESULT   POLLS     ms     RESULT   POLLS     ms")
    for name, old, new in zip(NAMES, stock, patched):
        mark = ">" if (old.rc, old.polls) != (new.rc, new.polls) else " "
        print(f"{mark} {name:20} {old.display()}     {new.display()}")
    check("stock", stock, STOCK, mv)
    check("patched", patched, PATCHED, mv)
    print("\nPASS   6 scenarios per build, including successful recovery")
    print("Times use the simulated Zephyr clock. No physical bus faults injected.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        sys.exit(f"compare: {error}")
