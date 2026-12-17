#!/usr/bin/env bash
# Paced (camera-style) energy comparison of CPU governors with a TensorRT engine.
#
#   sudo ./paced_matrix.sh model.engine [duration_s=60] [reps=5] [fps=30]
#   fps may be a comma list for a sweep, e.g. 30,60,90,120
#
# Per run: governor set -> settle -> jpower (10 s idle baseline) wrapping
# bench/paced.py (5 s paced warm-up, then `duration_s` timed seconds). Runs are
# grouped by repeat (every governor x fps once per repeat) and shuffled within each
# repeat, so thermal drift and run order are spread across governors. The order is
# saved in order.txt; fix it with SEED=n.
#
# Governors (override with GOVS="schedutil performance"):
#   schedutil         stock governor
#   performance       max frequency always
#   inferboost        low floor, boosted only for the compute part of each frame
#   userspace_min     userspace governor pinned at the minimum frequency (this kernel has no powersave)
#   inferboost_floor  control: inferboost governor, boost never set (always at the floor)
# The two inferboost rows need the module: sudo insmod ../kmod/inferboost.ko
#
# Needs root. Saves the original governors and restores them on exit. Never runs
# jetson_clocks and never changes nvpmodel. Refuses to start while any process named in
# BUSY_PROCS runs (space-separated, default "node"), so background load can't skew power.
# Each CSV also logs CPU policy clocks, GPU clock and busy (gpu_load_permille) and, as
# root, EMC rate (emc_hz) every 10 ms; GPU devfreq trans_stat is saved before/after each run.
# Optional protocol notes for the record: FAN_MODE=... ROOM_C=... in the environment.
set -euo pipefail
umask 022

ENGINE=${1:?usage: sudo $0 model.engine [duration_s] [reps] [fps]}
DUR=${2:-60}
REPS=${3:-5}
FPS_LIST=${4:-30}
SEED=${SEED:-$RANDOM}
HERE=$(cd "$(dirname "$0")" && pwd)
JPOWER=${JPOWER:-$HERE/../sampler/jpower}
USER_HOME=$(getent passwd "${SUDO_USER:-$USER}" | cut -d: -f6)
PY=${PY:-$USER_HOME/venvs/lt2m/bin/python}
BOOST=/sys/module/inferboost/parameters/boost
OUT=$HERE/results/paced-$(date +%Y%m%d-%H%M%S)
GOVS=${GOVS:-"schedutil performance inferboost inferboost_floor"}

[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
for proc in ${BUSY_PROCS:-node}; do
  if pgrep -x "$proc" >/dev/null; then
    echo "$proc is running: close it before measuring (power protocol)"; exit 1
  fi
done
if systemctl is-active --quiet display-manager 2>/dev/null || systemctl is-active --quiet graphical.target 2>/dev/null; then
  echo "WARNING: desktop is running (not headless). Protocol wants: sudo systemctl isolate multi-user.target"
fi
[ -x "$JPOWER" ] || { echo "build the sampler first: make -C $HERE/../sampler"; exit 1; }
[ -x "$PY" ] || { echo "python not found at $PY (set PY=...)"; exit 1; }
[ -f "$ENGINE" ] || { echo "no engine at $ENGINE"; exit 1; }
mkdir -p "$OUT"

POLICIES=(/sys/devices/system/cpu/cpufreq/policy*)
for p in "${POLICIES[@]}"; do echo "$p $(cat "$p/scaling_governor")"; done > "$OUT/orig_governors.txt"
GPU_DEVFREQ=/sys/class/devfreq/17000000.gpu
NOM_CPU_MIN=$(cat "${POLICIES[0]}/scaling_min_freq"); NOM_CPU_MAX=$(cat "${POLICIES[0]}/scaling_max_freq")
NOM_GPU_MIN=$(cat "$GPU_DEVFREQ/min_freq" 2>/dev/null || echo 0)
# jetson_clocks (or jtop / another user) pins min=max and makes governor comparisons meaningless.
# Abort instead of collecting hours of invalid data.
check_clocks() {
  local bad="" p
  for p in "${POLICIES[@]}"; do
    [ "$(cat "$p/scaling_min_freq")" = "$NOM_CPU_MIN" ] || bad="$bad cpu-min($p=$(cat "$p/scaling_min_freq"), want $NOM_CPU_MIN)"
  done
  [ "$(cat "$GPU_DEVFREQ/min_freq" 2>/dev/null || echo 0)" = "$NOM_GPU_MIN" ] || bad="$bad gpu-min($(cat "$GPU_DEVFREQ/min_freq"), want $NOM_GPU_MIN)"
  if [ -n "$bad" ]; then
    echo "ABORT ($1): clock limits changed since start:$bad"
    echo "Something pinned the clocks (jetson_clocks? jtop? another user?). Data from here on would be invalid."
    : > "$OUT/INVALID_clocks_changed_at_$1"
    exit 1
  fi
}
TR=/sys/kernel/tracing; [ -d "$TR" ] || TR=/sys/kernel/debug/tracing
restore() {
  [ -w "$TR/tracing_on" ] && { echo 0 > "$TR/tracing_on"; echo 0 > "$TR/events/power/cpu_frequency/enable"; } 2>/dev/null || true
  while read -r p g; do echo "$g" > "$p/scaling_governor" 2>/dev/null || true; done < "$OUT/orig_governors.txt"
  [ -w "$BOOST" ] && echo 0 > "$BOOST" || true
  echo "governors restored"
}
trap restore EXIT

AVAIL=$(cat "${POLICIES[0]}/scaling_available_governors")
RUN=()
for g in $GOVS; do
  base=${g%%_floor}; [ "$g" = userspace_min ] && base=userspace
  if [[ " $AVAIL " == *" $base "* ]]; then RUN+=("$g"); else echo "note: governor $base not available, skipping $g"; fi
done
[ ${#RUN[@]} -gt 0 ] || { echo "no governors to run"; exit 1; }

# hottest readable thermal zone in deg C (some zones return EAGAIN; skip them)
tempc() {
  local m=0 t z
  for z in /sys/class/thermal/thermal_zone*/temp; do
    t=$(cat "$z" 2>/dev/null) || continue
    [[ $t =~ ^[0-9]+$ ]] && (( t > m )) && m=$t
  done
  awk -v m="$m" 'BEGIN { printf "%.1f", m/1000 }'
}

{
  echo "date: $(date -Is)"
  cat /etc/nv_tegra_release 2>/dev/null
  echo "kernel: $(uname -r)"
  echo "nvpmodel: $(nvpmodel -q 2>/dev/null | tr '\n' ' ')"
  echo "jetson_clocks:"; jetson_clocks --show 2>/dev/null | sed -n 1,12p
  echo "headless: display-manager=$(systemctl is-active display-manager 2>/dev/null) graphical.target=$(systemctl is-active graphical.target 2>/dev/null) (boot default: $(systemctl get-default 2>/dev/null))"
  echo "fan_mode: ${FAN_MODE:-unrecorded}   room_temp_c: ${ROOM_C:-unrecorded}"
  echo "tensorrt/torch: $("$PY" -c 'import sys,torch;sys.path.append("/usr/lib/python3.10/dist-packages");import tensorrt;print(tensorrt.__version__, torch.__version__)' 2>&1 | tail -1)"
  echo "engine: $ENGINE ($(stat -c %s "$ENGINE") bytes)"
  echo "config: fps=$FPS_LIST seed=$SEED duration_s=$DUR reps=$REPS governors=${RUN[*]}"
  echo "start temp_c: $(tempc)"
} > "$OUT/board.txt"
"$JPOWER" --list > "$OUT/sensors.txt"
grep -q '^  emc_hz' "$OUT/sensors.txt" || echo "WARNING: emc_hz not readable (debugfs path differs?); EMC frequency will not be logged. Check: sudo cat /sys/kernel/debug/clk/emc/clk_rate"
GPU_DEVFREQ=/sys/class/devfreq/17000000.gpu
echo "governors: ${RUN[*]}  fps: $FPS_LIST  duration: ${DUR}s  reps: $REPS  -> $OUT"

IFS=, read -ra FPSES <<< "$FPS_LIST"
: > "$OUT/order.txt"
for r in $(seq 1 "$REPS"); do
  while read -r g fps; do
    base=${g%%_floor}; [ "$g" = userspace_min ] && base=userspace
    for p in "${POLICIES[@]}"; do echo "$base" > "$p/scaling_governor"; done
    if [ "$g" = userspace_min ]; then   # this kernel has no powersave: userspace at the minimum frequency is the same thing
      for p in "${POLICIES[@]}"; do cat "$p/scaling_min_freq" > "$p/scaling_setspeed"; done
    fi
    [ -w "$BOOST" ] && echo 0 > "$BOOST"
    tag="$g@$fps-$r"
    echo "$tag" >> "$OUT/order.txt"
    EXTRA=()
    [ "$g" = inferboost ] && EXTRA=(--boost)
    sleep 10   # settle clocks, rails and temperature
    check_clocks "before-$tag"
    echo "temp_c_before: $(tempc)" > "$OUT/$tag.temp"
    : > "$OUT/$tag.markers.txt"
    cp "$GPU_DEVFREQ/trans_stat" "$OUT/$tag.gpu_trans_before" 2>/dev/null || true
    JPOWER_MARKERS="$OUT/$tag.markers.txt" "$JPOWER" -i 10 --idle 10 \
      -o "$OUT/$tag.csv" -s "$OUT/$tag.json" -- \
      "$PY" "$HERE/paced.py" "$ENGINE" --fps "$fps" --duration "$DUR" "${EXTRA[@]}" --out "$OUT/$tag.run.json" \
      > "$OUT/$tag.log" 2> "$OUT/$tag.stderr"
    check_clocks "after-$tag"
    echo "temp_c_after: $(tempc)" >> "$OUT/$tag.temp"
    cp "$GPU_DEVFREQ/trans_stat" "$OUT/$tag.gpu_trans_after" 2>/dev/null || true
    echo "done $tag"
  done < <(for fps in "${FPSES[@]}"; do for g in "${RUN[@]}"; do echo "$g $fps"; done; done | shuf --random-source=<(yes "$((SEED + r))"))
done

# Dedicated ftrace run: inferboost at 90 fps, 15 s. NOT part of the energy data (tracing and the
# per-frame trace_marker writes perturb power). Answers: is the extra per-frame time the sysfs
# write or the frequency transition?
if [[ " ${RUN[*]} " == *" inferboost "* && " ${FPSES[*]} " == *" 90 "* ]]; then
  if [ -w "$TR/tracing_on" ] && [ -d "$TR/events/power/cpu_frequency" ]; then
    echo "ftrace run: inferboost@90, 15 s (not an energy run)"
    set +e
    for p in "${POLICIES[@]}"; do echo inferboost > "$p/scaling_governor"; done
    echo 0 > "$BOOST"
    old_clock=$(sed -n 's/.*\[\(.*\)\].*/\1/p' "$TR/trace_clock"); old_buf=$(awk '{print $1; exit}' "$TR/buffer_size_kb")
    echo 0 > "$TR/tracing_on"; echo > "$TR/trace"
    echo mono > "$TR/trace_clock"; echo 16384 > "$TR/buffer_size_kb"
    echo 1 > "$TR/events/power/cpu_frequency/enable"
    sleep 5
    echo 1 > "$TR/tracing_on"
    "$PY" "$HERE/paced.py" "$ENGINE" --fps 90 --duration 15 --warmup 2 --boost --trace \
      --stamps-out "$OUT/trace-inferboost@90.stamps.json" --out "$OUT/trace-inferboost@90.run.json" \
      > "$OUT/trace-inferboost@90.log" 2> "$OUT/trace-inferboost@90.stderr" || echo "trace run failed, see $OUT/trace-inferboost@90.stderr"
    echo 0 > "$TR/tracing_on"; echo 0 > "$TR/events/power/cpu_frequency/enable"
    cp "$TR/trace" "$OUT/trace-inferboost@90.trace.txt"
    echo "${old_clock:-local}" > "$TR/trace_clock" || echo "note: could not restore trace_clock to ${old_clock:-local}"
    echo "$old_buf" > "$TR/buffer_size_kb" || echo "note: could not restore buffer_size_kb to $old_buf"
    chmod a+r "$OUT"/trace-* 2>/dev/null
    echo 0 > "$BOOST"
    python3 "$HERE/analyze_trace.py" "$OUT/trace-inferboost@90.trace.txt" "$OUT/trace-inferboost@90.stamps.json" \
      | tee "$OUT/trace-inferboost@90.summary.txt"
    set -e
  else
    echo "WARNING: no writable tracefs or power:cpu_frequency event ($TR); skipping the ftrace run"
  fi
fi

python3 "$HERE/summarize_paced.py" "$OUT" | tee "$OUT/summary.txt"
