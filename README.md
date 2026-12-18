# Jetson Orin Nano · power, verified firmware and streaming audio

Start with the power scope. It replays a real 10.6-second TensorRT workload or
streams the Jetson's INA3221 rails and clocks into a terminal. The live view
needs no root privileges when the board exposes readable hwmon sensors.

![Power scope replay 3.2 seconds into a TensorRT run. Board input power rises from 7.19 to 11.75 W and the GPU reaches 100 percent load.](docs/terminal/power.png)

*The first 65 samples of a recorded TensorRT run. Each column represents
50 ms. The highlighted VDD_IN rail measures the whole board.*

```sh
make demo   # replay on a laptop, Python 3 standard library only
make live   # compile jpower and sample the Jetson at 50 ms
make check  # Linux tests, including fake sysfs and signed image verification
make r5     # cross-compile the audio buffer for Cortex-R5 using Clang
```

On Windows run `python p1-jetson-energy-dvfs/tools/scope.py` for replay.
Press **N** to switch rails, **Space** to freeze the display and **Q** to quit.
Live acquisition continues during a freeze. For a one-shot summary add `--once`.

<details>
<summary>View live telemetry on the Jetson Orin Nano (make live)</summary>

![Live power scope with three INA3221 rails, two CPU clock policies, GPU frequency and load, and zero timing gaps across 79 samples.](docs/terminal/live.png)

The live capture shows 6.07 W of board input power at 0% GPU load.
The vertical scale follows the visible samples, so check the wattage range
when comparing traces.

</details>

The [trace](p1-jetson-energy-dvfs/test/wafer.csv) comes from the first
[wafer classifier trial on December 17](https://github.com/KrishGaur1354/fab-analysis/tree/main/results/jetson/2026-12-17).
The Python replay independently integrates **121.374 J** against the C
sampler's **121.3736 J**. VDD_IN includes the other rails. The display keeps
66 samples per rail and updates totals incrementally.

## What runs today

| Folder | Project | Status |
|---|---|---|
| [`p1-jetson-energy-dvfs`](p1-jetson-energy-dvfs/) | Energy per inference under CPU frequency policies, with a custom cpufreq governor as a kernel module and a power-measurement harness | Working on a real board; **preliminary** results ([`docs/RESULTS.md`](p1-jetson-energy-dvfs/docs/RESULTS.md)) |
| [`p2-verified-boot`](p2-verified-boot/) | Signed firmware verifier, anti-rollback policy and fuzz harness | 10 image checks and 6 invalid counter checks on aarch64. MCUboot configuration only |
| [`p3-zephyr-spe-kws`](p3-zephyr-spe-kws/) | Streaming audio for the SPE (Cortex-R5) | Tested C windowing on aarch64 and cross-compiled for R5. Zephyr port and on-SPE inference remain open |
| [`p4-zephyr-ina3221`](p4-zephyr-ina3221/) | Zephyr driver fault injection with a Nano voltage snapshot and an emulated I²C bus | Reproduced a masked read error, reduced failed polls from 10 to 1, and passed both Twister tests. Submitted upstream as [zephyr#129925](https://github.com/zephyrproject-rtos/zephyr/pull/129925) (in review) |

## Reproduce the checks

On Linux, `make check` needs a C11 compiler, Make, Python 3 with
`cryptography`, and OpenSSL 3 development headers. The tests run against
temporary fixtures and disposable signing keys. No dataset, GPU or board
access is needed. The separate `make r5` target needs Clang and GNU size.
An optional [GitHub Actions example](.github/check.yml.example) runs the
checks and sanitizers when installed as `.github/workflows/check.yml`.

The scope and tests leave power settings alone. The optional governor
benchmark scripts require root and temporarily change CPU frequency policy.
In [the paced experiment](p1-jetson-energy-dvfs/docs/RESULTS.md), holding
the minimum CPU frequency used 3.9–4.6% less energy per frame than schedutil
at 30–120 fps on one workload. Per-frame boosting lost that advantage.
The high-rate estimates and invalid clock-pinned sweep are documented separately.

## Licence

MIT except for the GPL-2.0 Linux kernel module in `p1-jetson-energy-dvfs/kmod/`
and the [Apache-2.0](LICENSES/Apache-2.0.txt) Zephyr project in `p4-zephyr-ina3221/`.
