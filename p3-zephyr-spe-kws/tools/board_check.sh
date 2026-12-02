#!/usr/bin/env bash
# Read-only inventory of a Jetson for the SPE project. Changes nothing.
#   ./board_check.sh > board_check.txt
echo "== release";        cat /etc/nv_tegra_release 2>/dev/null || echo "no /etc/nv_tegra_release"
echo "== kernel";         uname -a
echo "== model";          tr -d '\0' < /proc/device-tree/model 2>/dev/null; echo
echo "== compatible";     tr '\0' ' ' < /proc/device-tree/compatible 2>/dev/null; echo
echo "== power mode";     nvpmodel -q 2>/dev/null || echo "nvpmodel needs sudo or is missing"
echo "== root device";    findmnt -n -o SOURCE /
echo "== mtd (QSPI)";     cat /proc/mtd 2>/dev/null || echo "no /proc/mtd"
echo "== device-tree nodes mentioning aon/spe/hsp"
find /proc/device-tree -maxdepth 2 \( -iname '*aon*' -o -iname '*spe*' -o -iname '*hsp*' \) 2>/dev/null | sort
echo "== aon/hsp/ivc drivers bound"
ls /sys/bus/platform/drivers 2>/dev/null | grep -iE 'aon|hsp|ivc|spe' || echo "(none matched)"
echo "== loaded modules (aon/hsp/ivc)"
lsmod | grep -iE 'aon|hsp|ivc' || echo "(none matched)"
echo "== kernel log mentioning aon/spe"
sudo -n dmesg 2>/dev/null | grep -iE 'aon|spe[^a-z]' | tail -20 || echo "run with sudo to read dmesg"
echo "== cross toolchain"
command -v arm-none-eabi-gcc && arm-none-eabi-gcc --version | head -1 || echo "arm-none-eabi-gcc not on PATH"
echo "== arch";           uname -m
