# Energy per inference under CPU frequency policies on Jetson Orin Nano

Measure how much energy one inference costs on a Jetson Orin Nano under different CPU
frequency policies, including a custom phase-aware cpufreq governor written as a Linux kernel
module (`inferboost`).

**Status: working, results preliminary.** Built and run on a Jetson Orin Nano 8GB Developer Kit
(Super), JetPack 6.2 (L4T 36.4.3), kernel 5.15.148-tegra. The module builds and loads on that
kernel and behaves as designed. The measurements are one workload on one board with 3 to 5
repeats; read [`docs/RESULTS.md`](docs/RESULTS.md) for what they do and do not show.

| Part | What it is |
|---|---|
| `sampler/jpower.c` | C tool: samples the INA3221 power rails and CPU/GPU clocks (plus GPU busy, and EMC when run as root) from sysfs at 10 ms, runs a command, reports energy (optionally above an idle baseline) |
| `kmod/inferboost.c` | Kernel module (GPL-2.0): cpufreq governor `inferboost` that holds a low floor frequency and jumps to max while user space flags an inference phase |
| `tools/markers.py`, `tools/analyze.py` | Mark inference windows from your own pipeline; attribute sampled energy to each window |
| `bench/run_matrix.sh` | Flat-out TensorRT engine under each governor (the GPU-bound case) |
| `bench/paced.py`, `bench/paced_matrix.sh` | **Paced, camera-style loop** at a fixed frame rate: CPU preprocessing, inference, then idle until the next deadline. Shuffled run order, temperatures, cpuidle residency, GPU/EMC clocks, optional ftrace run, clock-pinning guard |
| `bench/summarize_paced.py`, `bench/analyze_trace.py` | Per-setup summaries; splits per-frame cost into write, frame and frequency transition from an ftrace |
| `results-summary/` | Text summaries of every run, with a table saying which are valid |
| `test/make_fake_sysfs.sh` | Fake Orin Nano sysfs tree for testing the sampler off-board |

## Terminal scope

From this directory run `python3 tools/scope.py` for replay, or
`make -C sampler && python3 tools/scope.py --live` on the Jetson. Supply
`--csv run.csv --interval 10` to replay another 10 ms capture. The default
is 50 ms. Add `--once` for the whole CSV or 21 live readings.

The graph scales to the visible samples. Energy uses trapezoids over measured
timestamps. Gaps longer than 1.5 nominal periods are counted and highlighted,
with linear interpolation across the gap. A bad rail read leaves its mW field
empty, sets summary energy and average power to null and returns a failure.
An idle-baseline failure invalidates that rail too. The analysis tools reject
invalid samples and marker windows that extend outside the recording.

## What the data says so far (preliminary)

The [image classifier](bench/workload.json) ran at 30 to 120 fps with an INT8+FP16 TensorRT
engine. We measured VDD_IN over three 60 s windows per setup with the desktop running.
All three repeats shared the first eight positions in the run order. Percentages are energy
per frame relative to `schedutil`.

| fps | min frequency (floor) | schedutil | inferboost, boost per frame | performance |
|---|---|---|---|---|
| 30  | 175.7 mJ (-3.9%) | 182.8 | 181.1 (-0.9%) | 188.5 (+3.1%) |
| 60  | 92.7 (-4.6%)  | 97.1  | 98.3 (+1.3%)  | 100.4 (+3.4%) |
| 90  | 65.2 (-4.3%)  | 68.1  | 70.6 (+3.6%)  | 71.0 (+4.2%)  |
| 120 | 51.3 (-4.6%)  | 53.8  | 56.4 (+5.0%)  | 56.2 (+4.6%)  |

- While the minimum frequency still meets every deadline, holding it is the cheapest option.
  That is "minimum CPU frequency wins", not specific to `inferboost`.
- Toggling the boost per frame cost more than it saved, and caused a few missed deadlines.
- Past about 130 fps the floor can no longer keep up and `performance` wins on energy per frame
  (estimated, not directly measured; see `docs/RESULTS.md`).
- The flat-out GPU-bound loop ties across governors, as expected.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/energy_vs_schedutil-dark.png">
  <img alt="Grouped bars: energy per frame relative to schedutil at 30, 60, 90 and 120 fps. Holding the minimum frequency is 3.9 to 4.6 percent lower; boosting per frame is up to 5.0 percent higher; performance is 3.1 to 4.6 percent higher." src="docs/img/energy_vs_schedutil-light.png">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/power-dark.png">
  <img alt="Lines: mean VDD_IN power versus frame rate for four setups. The minimum-frequency setup is lowest at every rate, 6.15 W at 120 fps against 6.45 W for schedutil and about 6.75 W for performance and boost-per-frame." src="docs/img/power-light.png">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/deadline-dark.png">
  <img alt="Frame period minus mean compute time. This excludes boost writes. At 150 fps per-frame boosting missed all 45,000 deadlines despite a positive compute margin." src="docs/img/deadline-light.png">
</picture>

The third figure shows compute margin. The timer excludes both boost writes and scheduling
delays. At 150 fps the boosted loop missed [all 45,000 deadlines](results-summary/paced-20261127-155654/summary.txt).
The energy figures stop at 120 fps. Regenerate all
figures from the committed summaries with `python3 bench/plot_results.py` (needs matplotlib).

Known gaps: one workload; not run headless; the stock `powersave` governor does not exist on
this kernel, so the floor was tested through `inferboost` and a pinned `userspace` governor;
one sweep was invalidated because something pinned the clocks at maximum
(`results-summary/README.md`).

## Build and run

Needs a Jetson Orin Nano (or a compatible Tegra board), kernel headers for the running kernel
(`ls /lib/modules/$(uname -r)/build`), and root for the governor experiments. Nothing here
changes the power mode (`nvpmodel`) or runs `jetson_clocks`.

```
make -C sampler && ./sampler/jpower --list      # expect 3 rails and CPU/GPU clocks
./sampler/jpower -d 10 -o idle.csv              # 10 s idle check (about 1 sample per 10 ms)

make -C kmod
sudo insmod kmod/inferboost.ko
grep inferboost /sys/devices/system/cpu/cpufreq/policy0/scaling_available_governors
```

Governor smoke test (watch the clock move), then put everything back:

```
P=/sys/devices/system/cpu/cpufreq/policy0
sudo sh -c "echo inferboost > $P/scaling_governor"; cat $P/scaling_cur_freq     # floor
echo 1 | sudo tee /sys/module/inferboost/parameters/boost; sleep 1; cat $P/scaling_cur_freq   # max
echo 0 | sudo tee /sys/module/inferboost/parameters/boost
sudo sh -c "echo schedutil > $P/scaling_governor"   # also for policy4
sudo rmmod inferboost                               # the kernel refuses while a policy still uses it
```

### The paced benchmark

1. Download the exact [workload variant](bench/workload.json) from the
   [ONNX Model Zoo](https://github.com/onnx/models) as `workload.onnx`. Build the engine with
   `/usr/src/tensorrt/bin/trtexec --onnx=workload.onnx --int8 --fp16 --saveEngine=workload.engine`.
   Use the uncalibrated engine for energy measurements only.
2. A Python venv with NVIDIA's PyTorch wheel for your JetPack (CUDA build, not the CPU-only wheel).
   `paced.py` also imports JetPack's system `tensorrt` package.
3. For protocol-grade numbers, run headless and with nothing else running:
   `sudo systemctl isolate multi-user.target` (and `graphical.target` afterwards).
4. ```
   sudo insmod kmod/inferboost.ko
   sudo GOVS="userspace_min inferboost_floor schedutil performance inferboost" \
        FAN_MODE=default ROOM_C=24 \
        ./bench/paced_matrix.sh workload.engine 60 3 60,90,120,150
   sudo rmmod inferboost
   ```
   Arguments: engine, timed seconds per run, repeats, comma-separated frame rates. Results go to
   `bench/results/paced-<stamp>/` (git-ignored); `summary.txt` is printed at the end. The script
   refuses to run while any process listed in `BUSY_PROCS` (default `node`) is running, restores
   the original governors on exit, and aborts if the CPU or GPU minimum limits change during the
   sweep (as `jetson_clocks` would do).

Every number needs the protocol context: headless or not, power mode, `jetson_clocks` state, fan
mode, room temperature, warm-up, window length, repeats, versions. `board.txt` records most of it.

## Phase-aware boost in your own pipeline

```python
from markers import Markers
mk = Markers(boost=True)          # needs write access to the boost parameter
for batch in batches:             # group inferences so each window is >= 100 ms
    with mk.window("infer"):
        run_batch(batch)
```
Run it as `JPOWER_MARKERS=mk.txt ./sampler/jpower -i 5 --idle 5 -o run.csv -s run.json -- python3 your_script.py`,
then `python3 tools/analyze.py run.csv mk.txt --idle-mw <idle_mw from run.json>`.

## Caveats worth knowing

- VDD_IN already includes the other two rails, so never add rails together.
- The INA3221 averages over its own conversion window, so per-window numbers under about
  100 ms are noisy.
- Idle baselines differ by governor (`performance` idles higher than `schedutil`), so
  idle-subtracted energy is not comparable across governors. Compare absolute window power.
- A TensorRT engine is GPU-bound; the CPU governor mostly changes CPU-side idle power.
- Frequency switching goes through `cpufreq_update_policy()`; its cost per frame is an open
  question here (see `docs/RESULTS.md`).
- If a setup cannot keep the frame rate, its energy window must run to the real finish; the
  current scripts handle this, older summaries in `results-summary/` flag where they did not.
- `jetson_clocks`, jtop controls, or another user can pin the clocks mid-sweep and silently
  invalidate a comparison. The script aborts on that; check `results-summary/README.md` for the
  one run it happened in.

## Licence

MIT for the userspace code; the kernel module is GPL-2.0 (see the SPDX header and
`MODULE_LICENSE`). See the repository `LICENSE`.
