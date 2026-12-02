#!/usr/bin/env bash
# Build NVIDIA's SPE FreeRTOS demo firmware for T234 (Orin). Build only: this
# script never flashes anything.
#
#   SPE_FREERTOS_BSP=~/spe/spe-freertos-bsp \
#   TOOLCHAIN=~/toolchains/arm-gnu-toolchain-13.2.Rel1-aarch64-arm-none-eabi \
#   ./build_spe_fw.sh
#
# The toolchain must be an arm-none-eabi toolchain for the machine you build on
# (AArch64-hosted to build on the Nano, x86_64-hosted to build on a PC). Use the
# version the SPE guide for your exact L4T release names.
set -euo pipefail
: "${SPE_FREERTOS_BSP:?set SPE_FREERTOS_BSP to the folder holding rt-aux-cpu-demo-fsp, fsp and freertos}"
: "${TOOLCHAIN:?set TOOLCHAIN to the extracted arm-none-eabi toolchain folder}"
export SPE_FREERTOS_BSP
export CROSS_COMPILE="$TOOLCHAIN/bin/arm-none-eabi-"
"${CROSS_COMPILE}gcc" --version | head -1
cd "$SPE_FREERTOS_BSP/rt-aux-cpu-demo-fsp"
make -j"$(nproc)" bin_t23x
ls -l out/*/spe.bin
sha256sum out/*/spe.bin
echo "built. Flashing is a separate, deliberate step: see FLASHING.md"
