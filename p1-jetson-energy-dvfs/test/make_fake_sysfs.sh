#!/bin/sh
# Create a new fixture without deleting or overwriting existing data.
set -eu
if [ "$#" -gt 0 ]; then
    R=$1
    mkdir -- "$R"
else
    R=$(mktemp -d)
fi
H=$R/sys/class/hwmon/hwmon1
mkdir -p "$H" "$R/sys/class/hwmon/hwmon0"
echo ina3221 > "$H/name"
echo cpu_thermal > "$R/sys/class/hwmon/hwmon0/name"
i=1
for l in VDD_IN VDD_CPU_GPU_CV VDD_SOC; do
    echo "$l" > "$H/in${i}_label"
    echo 5000 > "$H/in${i}_input"
    echo $((1000/i)) > "$H/curr${i}_input"
    i=$((i+1))
done
for p in 0 4; do
    d=$R/sys/devices/system/cpu/cpufreq/policy$p
    mkdir -p "$d"
    echo 1510400 > "$d/scaling_cur_freq"
done
mkdir -p "$R/sys/class/devfreq/17000000.gpu"
echo 624750000 > "$R/sys/class/devfreq/17000000.gpu/cur_freq"
echo "$R"
