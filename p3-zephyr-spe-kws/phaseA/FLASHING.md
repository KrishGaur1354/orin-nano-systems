# Flashing the SPE firmware (Phase A, do this deliberately)

Source: NVIDIA's "Jetson Sensor Processing Engine (SPE) Developer Guide" for
R36.x, Compiling and flashing page. Use the guide that matches the L4T release
`board_check.sh` reports; the toolchain version changed between R36.3 and R36.4.

What you need:
- An x86_64 Ubuntu PC with the `Linux_for_Tegra` folder for exactly your L4T
  release (the one used to flash the board), and a USB-C cable.
- The board in recovery mode.
- The lab's OK, since it's the lab's board.

Steps (from the guide, R36.x):
1. Back up the stock image: `cp Linux_for_Tegra/bootloader/spe_t234.bin ~/spe_t234.stock.bin`.
2. Copy your build: `cp out/t23x/spe.bin Linux_for_Tegra/bootloader/spe_t234.bin`
   (check the exact `out/` subfolder name from the build output).
3. Flash only the SPE partition:
   `sudo ./flash.sh -k A_spe-fw <board config> internal`
   For the Orin Nano dev kit the board config is normally `jetson-orin-nano-devkit`;
   check the Quick Start for your release.

Known risk: SPE firmware runs very early in boot. NVIDIA's forum has a report of
an Orin Nano (R36.4.3) that hung and then timed out during reflash after a
modified SPE image. Change one thing at a time, keep the stock `spe_t234.bin`,
and restore it with the same `-k A_spe-fw` command if the board misbehaves. A
full reflash from the PC in recovery mode is the last resort.
