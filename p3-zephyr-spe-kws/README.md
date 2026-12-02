# Zephyr RTOS on the Jetson Orin Nano SPE, with an on-SPE wake word

The Orin's Sensor Processing Engine (SPE) is an always-on Arm Cortex-R5 next to
the main CPUs. NVIDIA ships FreeRTOS-based firmware for it. This project ports
Zephyr to it and runs a tiny wake-word model there that wakes the main CPU.

| Folder | What it is | Status |
|---|---|---|
| `tools/board_check.sh` | Read-only inventory: L4T release, kernel, QSPI partitions, SPE/AON nodes and drivers, toolchain | Ran on an Orin Nano Super (JetPack 6.2): no AON/SPE nodes in the top two device-tree levels; `tegra234-aon` and `tegra-hsp` drivers bound; no `arm-none-eabi-gcc` on the board |
| `phaseA/build_spe_fw.sh` | Builds NVIDIA's SPE FreeRTOS demo firmware (build only, never flashes) | Ready once you download the BSP and toolchain |
| `phaseA/FLASHING.md` | How to flash only the SPE partition, with backup and recovery | Needs an x86 Ubuntu PC |
| `phaseB/README.md` | Checklist and order of work for the Zephyr port | Plan; addresses come from Phase A |
| `kws/train_kws.py` | Trains a 24K-parameter DS-CNN wake-word model, exports INT8 TFLite (about 47 KB) and a C array | Pipeline smoke-tested here; real training not run yet |

## Running the board check (about 30 minutes, nothing risky)

```
./tools/board_check.sh > board_check.txt 2>&1
```
Send me `board_check.txt`. The L4T release in it decides which SPE guide,
BSP and toolchain version to use.

Then, if there's time, build NVIDIA's SPE firmware on the Nano itself (no flashing):

1. From the Jetson Linux release page for your exact L4T version, download the
   SPE FreeRTOS sources (listed in the Sources section) and extract them.
2. From Arm's GNU toolchain download page, get the AArch64 Linux hosted
   `arm-none-eabi` toolchain in the version your SPE guide names
   (R36.4 names 13.2.rel1), and extract it.
3. Build:
```
SPE_FREERTOS_BSP=~/spe/<extracted folder> TOOLCHAIN=~/toolchains/<toolchain folder> ./phaseA/build_spe_fw.sh
```
A built `spe.bin` with a checksum means Phase A's build half works. Flashing
waits until you have the PC side ready; read `phaseA/FLASHING.md` first.

## Wake-word model (laptop or Nano 5, not the Jetson)

```
pip install tensorflow numpy
python3 kws/train_kws.py --synthetic                    # 1-minute check
python3 kws/train_kws.py --data <speech_commands_v0.02> --wake marvin
```
Speech Commands v0.02 is Google's public dataset (about 2.3 GB). The report
gives float vs INT8 accuracy and the model size; those two numbers go in the README.

## Order of work

1. Phase A: build, then flash and run NVIDIA's own demo, so the boot flow is understood.
2. Phase B: minimal Zephyr port (boot, timer, UART, GPIO). This alone is the resume line.
3. Phase C (stretch): mailbox to Linux and the wake-word model on the SPE.
