# Phase B: minimal Zephyr port to the T234 SPE (Cortex-R5)

Goal: Zephyr boots on the SPE and prints over its UART, with a system timer and
one GPIO. Do not start until Phase A has a working rebuilt NVIDIA image, because
Phase A gives you the facts this port needs.

Facts to pull out of the NVIDIA SPE BSP (do not guess any of them):
- [ ] Memory map: load address and size of the SPE's TCM/SRAM, from the BSP's
      linker script.
- [ ] Image format the boot chain expects for `spe_t234.bin` (header, entry
      point), from the BSP's build rules.
- [ ] Interrupt controller (the BSP's VIC driver) and its base address.
- [ ] Timer the FreeRTOS port uses for its tick, and its base address and clock.
- [ ] UART used for the SPE console, its base address and clock.
- [ ] What the CCPLEX/Linux side expects from the SPE at boot (if the main CPU
      waits on an SPE handshake, Zephyr must provide it or boot will hang).

Zephyr pieces to write, in this order:
1. `soc/nvidia/t234_spe/`: SoC Kconfig and linker setup for Cortex-R5.
2. `boards/nvidia/jetson_orin_nano_spe/`: board DTS with memory, UART, timer,
   interrupt controller.
3. Drivers Zephyr lacks (likely the VIC interrupt controller and the timer).
4. `samples/hello_world` boots and prints.

Zephyr already supports Cortex-R5 cores on other SoCs (for example Xilinx
ZynqMP RPU), which is the closest template to copy from.

Phase C (stretch): HSP mailbox messages to Linux, then the keyword-spotting
model in `../kws` running on the SPE and waking the main CPU.
