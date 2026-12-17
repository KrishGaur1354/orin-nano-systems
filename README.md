# Jetson Orin Nano · power, verified firmware and streaming audio

Start with the power scope. It replays a real 10.6-second TensorRT workload or
streams the Jetson's INA3221 rails and clocks into a terminal. The live view
needs no root privileges when the board exposes readable hwmon sensors.

```sh
make demo   # replay on a laptop, Python 3 standard library only
make live   # compile jpower and sample the Jetson at 50 ms
make check  # Linux tests, including fake sysfs and signed image verification
make r5     # cross-compile the audio buffer for Cortex-R5 using Clang
```

On Windows run `python p1-jetson-energy-dvfs/tools/scope.py` for replay.
Press **N** to switch rails, **Space** to freeze the display and **Q** to quit.
Live acquisition continues during a freeze. For a one-shot summary add `--once`.

```text
ORIN   /   POWER SCOPE                                         REPLAY
  10.60 s      213 samples   max dt   50.0 ms   gaps 0

  RAIL                 NOW W     AVERAGE W    PEAK W     ENERGY J
> VDD_IN                9.960       11.450    11.745      121.374
  VDD_CPU_GPU_CV        4.153        5.547     5.844       58.794
  VDD_SOC               2.500        2.495     2.500       26.442
```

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

MIT, except the Linux kernel module in `p1-jetson-energy-dvfs/kmod/`, which is GPL-2.0 as the
kernel requires. See `LICENSE`.
