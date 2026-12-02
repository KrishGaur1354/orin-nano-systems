#!/usr/bin/env bash
# Energy of one TensorRT engine under different CPU frequency governors.
#
#   sudo ./run_matrix.sh model.engine [iterations=500] [reps=3]
#
# Needs root (it switches governors). It saves the original governors and puts
# them back on exit, even after Ctrl-C. It never runs jetson_clocks and never
# changes the nvpmodel power mode; it only records which mode you are in.
set -euo pipefail

ENGINE=${1:?usage: sudo $0 model.engine [iterations] [reps]}
ITERS=${2:-500}
REPS=${3:-3}
HERE=$(cd "$(dirname "$0")" && pwd)
JPOWER=${JPOWER:-$HERE/../sampler/jpower}
TRTEXEC=${TRTEXEC:-/usr/src/tensorrt/bin/trtexec}
BOOST=/sys/module/inferboost/parameters/boost
OUT=$HERE/results/$(date +%Y%m%d-%H%M%S)

[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
[ -x "$JPOWER" ] || { echo "build the sampler first: make -C $HERE/../sampler"; exit 1; }
[ -x "$TRTEXEC" ] || { echo "trtexec not found at $TRTEXEC (set TRTEXEC=...)"; exit 1; }
[ -f "$ENGINE" ] || { echo "no engine at $ENGINE"; exit 1; }
mkdir -p "$OUT"

POLICIES=(/sys/devices/system/cpu/cpufreq/policy*)
for p in "${POLICIES[@]}"; do echo "$p $(cat "$p/scaling_governor")"; done > "$OUT/orig_governors.txt"
restore() {
  while read -r p g; do echo "$g" > "$p/scaling_governor" 2>/dev/null || true; done < "$OUT/orig_governors.txt"
  [ -w "$BOOST" ] && echo 0 > "$BOOST" || true
  echo "governors restored"
}
trap restore EXIT

{ cat /etc/nv_tegra_release 2>/dev/null; uname -r; nvpmodel -q 2>/dev/null || true; } > "$OUT/board.txt"
"$JPOWER" --list > "$OUT/sensors.txt"

AVAIL=$(cat "${POLICIES[0]}/scaling_available_governors")
GOVS=()
for g in schedutil performance powersave inferboost; do
  [[ " $AVAIL " == *" $g "* ]] && GOVS+=("$g")
done
[[ " ${GOVS[*]} " == *" inferboost "* ]] || echo "note: inferboost not loaded (sudo insmod ../kmod/inferboost.ko to include it)"
echo "governors: ${GOVS[*]}  iterations: $ITERS  reps: $REPS  -> $OUT"

for g in "${GOVS[@]}"; do
  for p in "${POLICIES[@]}"; do echo "$g" > "$p/scaling_governor"; done
  for r in $(seq 1 "$REPS"); do
    sleep 3   # let clocks and rails settle
    tag="$g-$r"
    CMD=("$TRTEXEC" --loadEngine="$ENGINE" --iterations="$ITERS" --duration=0 --warmUp=200)
    if [ "$g" = inferboost ]; then
      # Whole-run boost: trtexec is one long GPU phase. Per-phase boosting needs
      # your own pipeline with tools/markers.py (Markers(boost=True)).
      "$JPOWER" -i 10 --idle 3 -o "$OUT/$tag.csv" -s "$OUT/$tag.json" -- \
        sh -c 'echo 1 > '"$BOOST"'; "$@"; rc=$?; echo 0 > '"$BOOST"'; exit $rc' sh "${CMD[@]}" \
        > "$OUT/$tag.trtexec.log" 2> "$OUT/$tag.stderr"
    else
      "$JPOWER" -i 10 --idle 3 -o "$OUT/$tag.csv" -s "$OUT/$tag.json" -- "${CMD[@]}" \
        > "$OUT/$tag.trtexec.log" 2> "$OUT/$tag.stderr"
    fi
    echo "done $tag"
  done
done

python3 "$HERE/summarize.py" "$OUT" "$ITERS" | tee "$OUT/summary.txt"
