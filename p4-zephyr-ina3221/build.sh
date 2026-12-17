#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run from a west workspace, once with each version of the driver.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
: "${ZEPHYR_BASE:?export ZEPHYR_BASE pointing to your Zephyr checkout}"
mode=${1:-}
patch=$here/upstream/ina3221.patch
case "$mode" in
  stock) git -C "$ZEPHYR_BASE" apply --check "$patch" ;;
  patched) git -C "$ZEPHYR_BASE" apply --reverse --check "$patch" ;;
  *) echo "usage: bash build.sh stock|patched" >&2; exit 2 ;;
esac
export ZEPHYR_TOOLCHAIN_VARIANT=host
flags=()
if [[ -n "${EXTRA_CFLAGS:-}" ]]; then flags+=("-DEXTRA_CFLAGS=$EXTRA_CFLAGS"); fi
west build -b native_sim/native/64 -d "build-rail-$mode" "$here/app" -- "${flags[@]}"
cp "build-rail-$mode/zephyr/zephyr.exe" "rail-$mode"
west build -b native_sim/native/64 -d "build-check-$mode" \
  "$here/upstream/tests/drivers/sensor/ina3221" -- "${flags[@]}"
rc=0
timeout 20 "build-check-$mode/zephyr/zephyr.exe" >"check-$mode.txt" 2>&1 || rc=$?
cat "check-$mode.txt"
if [[ "$mode" == stock ]]; then
  [[ $rc -ne 0 ]] && grep -q 'returned -14 after 10 polls' "check-$mode.txt" &&
    grep -q 'PASS - test_busy_then_ready' "check-$mode.txt" &&
    grep -q 'PROJECT EXECUTION FAILED' "check-$mode.txt" ||
    { echo "Stock regression was not reproduced" >&2; exit 1; }
  echo "Expected stock failure reproduced."
else
  [[ $rc -eq 0 ]]
  grep -q 'PROJECT EXECUTION SUCCESSFUL' "check-$mode.txt"
fi
