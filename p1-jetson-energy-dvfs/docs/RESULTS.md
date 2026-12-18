# Results and caveats: paced CPU-governor energy tests on Jetson Orin Nano (preliminary)

**Setup.** Orin Nano 8GB Super, JetPack 6.2 (L4T 36.4.3), kernel 5.15.148-tegra, MAXN_SUPER,
TensorRT 10.3.0, torch 2.8.0. The [image classification workload](../bench/workload.json) used a TensorRT engine built with
`--int8 --fp16`, no calibration (energy only, outputs meaningless). Paced camera-style loop: per
frame CPU preprocessing + H2D + inference + D2H + argmax, then sleep to the next deadline. 5 s
paced warm-up, 60 s timed window, INA3221 VDD_IN at 10 ms, `jetson_clocks` not run, fan
nvfancontrol (PWM 103), room 24 C, board temp 48-50 C throughout.
Run 1 (30 fps only): 5 repeats, fixed governor order. Run 2 (30/60/90/120 fps): 3 repeats,
temperatures logged. The [first eight positions](../results-summary/paced-20261127-134121/order.txt)
were identical in all three repeats despite the shuffle step (seed 18076).
Governors: schedutil, performance, inferboost with boost raised only for the compute part of each
frame, and `inferboost_floor` (inferboost governor, boost never set).

**Result, run 2 (mJ per frame on VDD_IN, mean of 3; change vs schedutil in brackets).**

| fps | inferboost_floor | schedutil | inferboost (boost/frame) | performance |
|---|---|---|---|---|
| 30  | 175.7 (-3.9%) | 182.8 | 181.1 (-0.9%) | 188.5 (+3.1%) |
| 60  | 92.7 (-4.6%)  | 97.1  | 98.3 (+1.3%)  | 100.4 (+3.4%) |
| 90  | 65.2 (-4.3%)  | 68.1  | 70.6 (+3.6%)  | 71.0 (+4.2%)  |
| 120 | 51.3 (-4.6%)  | 53.8  | 56.4 (+5.0%)  | 56.2 (+4.6%)  |

Repeat-to-repeat stdev is under 0.4 mJ/frame in every cell. Run 1 (30 fps, 5 repeats) agrees:
floor 175.9, boost 181.6, schedutil 182.9, performance 189.2.

**Deadlines.** The floor missed no deadline at any rate: frame time 7.2-7.9 ms mean, p99 7.4-8.1 ms,
even at 120 fps (8.33 ms period). Per-frame boost cut frame time to ~5.8 ms but missed 2 deadlines at
90 fps and 1 at 120 fps (all other setups: 0).

**Reading.** In this workload the lowest energy is simply holding the CPU at its minimum frequency
(729.6 MHz). Per-frame boost buys frame time nothing needs, costs +161 mW over the floor at 30 fps
and +620 mW at 120 fps, and from 60 fps up it is no better than schedutil, at 90-120 fps no better
than `performance` (within 1%). Part of the floor's advantage is lower idle power (baselines ~4.96 W for inferboost,
5.13 W schedutil, 5.27 W performance), so idle-subtracted energy is not comparable across governors;
absolute power in the window is the metric. The predicted crossover (floor missing deadlines near
120 fps) did not appear. Floor frame time falls as fps rises (7.86 ms at 30 fps, 7.22 ms at 120 fps);
cause not established. GPU stayed at 306 MHz (its minimum) in every setup, so it is not the GPU clock.
Cause of the boost overhead (toggle cost, voltage) is untested.

**Run 3: 150 and 200 fps, headless (display manager stopped), 5 repeats, identical [run order](../results-summary/paced-20261127-155654/order.txt) (seed 9751),
EMC/GPU logged. ESTIMATED: the table below is re-derived from process overrun, not measured; it is
NOT yet superseded: run 4 (below) was invalid, so this estimate stays the best data until a clean rerun.** Past ~130 fps the minimum-frequency setups can no longer keep up, so deadline
and energy must be read together. Real rates below are estimated from how long each process ran
past the nominal 60 s window (shutdown baseline ~0.8 s subtracted); mJ/frame = window power / real fps.

| setup | est. real fps at 150 | est. mJ/frame | est. real fps at 200 | est. mJ/frame |
|---|---|---|---|---|
| performance | ~150 (1 miss in 9000) | ~47.4 | ~191 | ~39.7 |
| schedutil | ~142 | ~47.2 | ~141 | ~47.8 |
| inferboost_floor | ~136 | ~46.5 | ~134 | ~47.2 |
| inferboost (boost/frame) | ~131 | ~53.3 | ~129 | ~54.2 |

At 150 fps only `performance` meets the deadline, at about the same energy per frame as the
others (47.4 vs 46.5-47.2), so the floor's 4-5% advantage is gone once the deadline is a constraint.
At 200 fps `performance` is the clear winner per frame (~39.7 vs ~47), because finishing the work
sooner spreads the large fixed power (~5 W idle plus GPU/memory) over more frames. The mJ/frame
column printed by the first version of the summary script is NOT valid for saturated rows
(it divides by frames that finished after the window); the script was fixed afterwards, and the
numbers above are re-derived estimates, not direct measurements.

Per-frame boost loses worse: its frames take 5.24 ms, shorter than the floor's 7.24 ms, yet its
real rate is lower (~131 vs ~136 fps at 150). That implies ~2.4 ms per frame of loop time outside
the timed frame, i.e. the two boost writes (cpufreq policy update + ramp). Inferred, not measured
directly; cpufreq trace events would confirm it.

EMC stayed at 2133 MHz and GPU at 306 MHz in every setup, so neither explains the floor's frame
time dropping from 7.86 ms (30 fps) to ~7.2 ms (>=120 fps). Untested hypothesis: at low fps the CPU
sleeps in deeper idle states between frames and wakes with cold caches.

**Run 4 (60/90/120/150 fps, `userspace_min` added, 3 repeats, headless): INVALID, do not use.**
Starting at about the 6th of 60 runs, the clocks were pinned at maximum for the rest of the sweep: CPU
scaling_min_freq effectively equal to max (even `userspace_min` and `inferboost_floor` sat at 1728 MHz),
GPU 1020 MHz, EMC 3199 MHz, VDD_IN 7.8-12.7 W against 5.3-6.3 W before, frame time ~3.1 ms against ~7.2 ms.
Every governor then ran at the same clocks, so no comparison is possible. Only run 5 (inferboost_floor@90-1)
shows a real 730 MHz floor. `jetson_clocks --show` at the start of the sweep was normal and the script never
calls `jetson_clocks`; the cause is not established (candidates: jtop, which runs as root here, another lab
user, or a manual toggle). The limits were back to normal (729.6 MHz / 306 MHz) afterwards. The script now
aborts as soon as CPU or GPU minimum limits differ from their values at start.
One thing is usable: in the pinned state the boost write itself costs only ~0.11 ms (on) + ~0.13 ms (off) per
frame (1330 frames at 90 fps). That is the write with no frequency transition to perform, so it does NOT
show where the ~2.4 ms per frame inferred in run 3 comes from; that remains open (transition cost or
something else), and the ftrace question is not answered. The ftrace run also hit a restore error
(`buffer_size_kb` could not be written back), fixed in the script.

**Caveats.**
1. **powersave does not exist on this kernel** (available: inferboost ondemand userspace performance
   schedutil), so run 3 silently skipped it. `inferboost_floor` is the hardware minimum frequency
   (729.6 MHz), so the finding is "minimum CPU frequency", not specific to inferboost. A
   `userspace_min` setup (userspace governor pinned at minimum) is now in the script to confirm.
2. **Runs 1 and 2 were not headless** (desktop running); run 3 was. Absolute power in runs 1-2
   includes desktop background load; governor comparisons are within the same condition.
3. Run 1 used a fixed governor order (schedutil, performance, inferboost, floor) and recorded no
   temperatures (script bug, fixed). Run order could have influenced all three sweeps.
4. 3 repeats in run 2 (protocol says 5); 97 late jpower samples over 48 runs (~0.03%).
5. One workload (1.2 ms GPU time per frame, ~6.5 ms CPU preprocessing), one board.
6. Earlier flat-out TensorRT loop (1 s windows) tied across governors, as expected for a GPU-bound run.

**Next.** Find out what pinned the clocks, then re-run 60/90/120/150 fps headless (saturation flagged, real
window, clock guard on), to find where the floor stops meeting deadlines and compare against
`performance` and `schedutil` on energy per frame at equal delivered fps. Optionally test the
cpuidle hypothesis (cpuidle state residency per run) and trace boost-write cost with ftrace.
