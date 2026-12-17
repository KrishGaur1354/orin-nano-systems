# INA3221 fault injection on Zephyr

What happens when the driver asks “is the conversion ready?” and the I²C
transaction itself fails? On the tested Zephyr revision, the driver treats
that failure as a successful read of a busy sensor. A persistent error becomes
a timeout after ten polls. A transient error can disappear altogether.

This project runs the **actual Zephyr INA3221 driver** twice on a Jetson
Orin Nano under `native_sim/native/64`. The [comparison tool](compare.py)
reads one VDD_IN voltage from Linux hwmon and feeds the same value to both
executables. The [I²C emulator](app/src/main.c) injects faults in software.
Linux retains control of the board's physical sensor. The SPE is not involved.

## Observed behavior

| Conversion status | Upstream | Proposed patch |
|---|---|---|
| Ready | OK, 1 poll | OK, 1 poll |
| Busy once, then ready | OK, 2 polls | OK, 2 polls |
| Persistent I²C failure | -EFAULT, 10 polls | **-EIO, 1 poll** |
| First read fails, next would succeed | OK, 2 polls | **-EIO, 1 poll** |
| Always busy | -EFAULT, 10 polls | -EFAULT, 10 polls |
| Next healthy fetch | OK, 1 poll | OK, 1 poll |

[Recorded terminal run](evidence/comparison.txt) · [Stock failure](evidence/stock.txt) · [Patched run](evidence/patched.txt) · [Twister report](evidence/twister.json)

The simulator used a 100 Hz kernel clock. The 200 ms and 20 ms values
are simulated times. The transferable result is the number of status reads
and the error returned. A caller can decide whether to retry a transient
transport failure. A legitimate busy indication still waits for conversion.

## Run the comparison

From the directory containing the built executables, run the following
commands with `P` pointing to this project.

```sh
python3 "$P/compare.py"                 # one read-only Nano hwmon snapshot
python3 "$P/compare.py" --mv 5000       # deterministic input on a Linux host
```

The comparison fails on missing records, unexpected errors, wrong poll counts,
voltage register reads on failed fetches or incorrect voltage conversions.
The C program uses a single enabled channel and 8 mV register increments.

## Reproduce both builds

The tested [Zephyr revision](https://github.com/zephyrproject-rtos/zephyr/commit/d136fb1bb1c5f45e6706904bc9ded9aa8d9f03cb)
is `d136fb1bb1c5`. Start in a west workspace with a clean checkout at this
revision. Use a Linux host with GCC, Ninja, CMake 3.28+, dtc, Python 3.12+
and the [Zephyr build tools](https://docs.zephyrproject.org/latest/develop/getting_started/index.html).
The native target uses the host compiler.

```sh
export P=/absolute/path/to/orin-nano-systems/p4-zephyr-ina3221
export ZEPHYR_BASE="$PWD/zephyr"
export ZEPHYR_TOOLCHAIN_VARIANT=host
# Only for the affected Ubuntu 22.04 AArch64 toolchain, see host note below
export EXTRA_CFLAGS=-fno-unwind-tables
bash "$P/build.sh" stock
git -C "$ZEPHYR_BASE" apply "$P/upstream/ina3221.patch"
bash "$P/build.sh" patched
python3 "$P/compare.py" --mv 5000
```

The stock step expects the specific failing assertion and verifies the healthy
control. The patched step requires both tests to pass. To run the upstream
suite in-tree on the patched checkout, use a fresh test destination.

```sh
(
  set -e
  dst="$ZEPHYR_BASE/tests/drivers/sensor/ina3221"
  if [ -e "$dst" ] || [ -L "$dst" ]; then
    echo "Destination already exists. Check the test files in $dst before continuing." >&2
    exit 1
  fi
  cp -R "$P/upstream/tests/drivers/sensor/ina3221" "$dst"
  west twister -p native_sim/native/64 -T "$dst" \
    -j 4 -i -x "EXTRA_CFLAGS=${EXTRA_CFLAGS:-}"
)
```

## Upstream review

The [driver diff](upstream/ina3221.patch) and [two ztests](upstream/tests/drivers/sensor/ina3221/)
are the proposed Zephyr change. Keep the demo, benchmark output and
[ARM64 host investigation](upstream/arm64-report.md) out of the driver PR.
The change is prepared for human review. It has not been submitted or merged.

The [draft PR description](upstream/pr-body.md) summarizes behavior and validation.
Before submitting, review and test the change, check licensing, disclose
assistance in the upstream commit and add your own DCO sign-off under the
[Zephyr contribution guidelines](https://docs.zephyrproject.org/latest/contribute/guidelines.html#ai-coding-assistants).
The project code and upstream material use [Apache-2.0](../LICENSES/Apache-2.0.txt).
