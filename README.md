# Jetson Orin Nano systems projects

Three small systems projects around the NVIDIA Jetson Orin Nano. Only the first has measured
results; the others are at the stage listed below.

| Folder | Project | Status |
|---|---|---|
| [`p1-jetson-energy-dvfs`](p1-jetson-energy-dvfs/) | Energy per inference under CPU frequency policies, with a custom cpufreq governor as a kernel module and a power-measurement harness | Working on a real board; **preliminary** results ([`docs/RESULTS.md`](p1-jetson-energy-dvfs/docs/RESULTS.md)) |
| [`p2-verified-boot`](p2-verified-boot/) | Signed firmware-image verifier with anti-rollback and fuzzing, then an MCUboot chain | Verifier done: 9/9 tests pass (container and Jetson aarch64). MCUboot config only, not built |
| [`p3-zephyr-spe-kws`](p3-zephyr-spe-kws/) | Zephyr on the Orin's SPE (Cortex-R5) and an on-SPE wake word | Board inventory script ran on the Orin Nano. SPE firmware build, flashing and the Zephyr port are not done |

Nothing in this repository flashes a board or changes the power mode. Project 1 switches CPU
governors during its benchmarks (it needs root) and puts the originals back on exit.

## Licence

MIT, except the Linux kernel module in `p1-jetson-energy-dvfs/kmod/`, which is GPL-2.0 as the
kernel requires. See `LICENSE`.
