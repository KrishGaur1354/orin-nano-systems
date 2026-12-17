# Streaming audio for the Jetson Orin Nano SPE

The Orin's Sensor Processing Engine (SPE) is an always-on Arm Cortex-R5 next to
the main CPUs. NVIDIA ships FreeRTOS-based firmware for it. The long-term goal
is a Zephyr port with on-SPE wake-word inference. The C buffer runs today
as a host test, with a freestanding object build for Cortex-R5.

## From audio blocks to model windows

[`kws/stream.c`](kws/stream.c) accepts irregular blocks of 16 kHz mono PCM16.
It retains 320 samples of overlap between 640-sample frames. A callback
writes 40 INT8 features per frame into a 49-row circular buffer. The first
window is ready at sample 16,000, followed by one window every 320 samples.
Copy the ring directly to a contiguous model input from the ready callback.

The stream occupies 3,252 bytes on the tested aarch64 host, excluding the
caller-owned tensor, callback scratch and stack. The test checks every sample
and feature position across 64,000 samples, 199 frames and 151 windows.
It uses deterministic feature tags. The log-mel implementation, microphone
driver, inference runtime and wake signal are still needed on target.

```sh
cc -std=c11 -Wall -Wextra -Werror kws/stream.c kws/test_stream.c -o test_stream
./test_stream
make -C .. r5
```

The cross-build produced a 464-byte text section with Clang 23.1.7 at
`-Os`. This measures one relocatable object, excluding startup and libraries.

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
The L4T release in `board_check.txt` decides which SPE guide,
BSP and toolchain version to use.

Build NVIDIA's SPE firmware on the Nano itself without flashing:

1. From the Jetson Linux release page for your exact L4T version, download the
   SPE FreeRTOS sources (listed in the Sources section) and extract them.
2. From Arm's GNU toolchain download page, get the AArch64 Linux hosted
   `arm-none-eabi` toolchain in the version your SPE guide names
   (R36.4 names 13.2.rel1), and extract it.
3. Build:
```
SPE_FREERTOS_BSP=~/spe/bsp TOOLCHAIN=~/toolchains/arm bash phaseA/build_spe_fw.sh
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
gives float vs INT8 accuracy and the model size. Synthetic results only test the pipeline.

## Order of work

1. Phase A: build, then flash and run NVIDIA's own demo, so the boot flow is understood.
2. Phase B: minimal Zephyr port (boot, timer, UART, GPIO).
3. Phase C (stretch): mailbox to Linux and the wake-word model on the SPE.
