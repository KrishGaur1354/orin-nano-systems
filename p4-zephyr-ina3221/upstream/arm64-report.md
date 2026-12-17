# ARM64 native simulator reproduction

Independent follow-up for [Zephyr issue #126875](https://github.com/zephyrproject-rtos/zephyr/issues/126875).
These observations concern the native simulator toolchain and are independent
of the INA3221 patch.

I reproduced the linker diagnostic and SIGABRT on a physical Jetson Orin Nano
running Ubuntu 22.04.5 LTS, aarch64, GCC 11.4.0 and GNU ld 2.38. Zephyr was
at `d136fb1bb1c5f45e6706904bc9ded9aa8d9f03cb`. No QEMU was involved.

```sh
export ZEPHYR_TOOLCHAIN_VARIANT=host
west build -b native_sim/native/64 -d build-ring zephyr/tests/lib/ringbuffer \
  -- -DCONFIG_UBSAN=n
./build-ring/zephyr/zephyr.exe
gdb -nx -batch -ex run -ex 'thread apply all bt 12' --args build-ring/zephyr/zephyr.exe
```

The link completed with `no .eh_frame_hdr table will be created` for
`zephyr.elf.loc_cpusw.o(.eh_frame)`. The plain run aborted during
`test_ringbuffer_copy_api`. Under GDB the first test completed before
the abort. GDB warned `Found an FDE when not expecting it`. One exiting
thread showed this call chain, with paths and addresses omitted.

```text
__GI_abort
__GI___pthread_unwind
__do_cancel
__GI___pthread_exit
nct_exit_this_thread
abort_tail
nct_swap_threads
arch_swap
```

`readelf -wf build-ring/zephyr/zephyr.exe` reported an invalid FDE length at
offset `0x002e30`. Rebuilding with one extra compiler flag removed the link
diagnostic. All 18 tests passed on the first run and three consecutive reruns.

```sh
west build -b native_sim/native/64 -d build-ring-no-unwind zephyr/tests/lib/ringbuffer \
  -- -DCONFIG_UBSAN=n -DEXTRA_CFLAGS=-fno-unwind-tables
./build-ring-no-unwind/zephyr/zephyr.exe
```

This isolates a toolchain-dependent difference and provides a local workaround.
Disabling unwind tables can affect debugging. These runs do not establish
which link step introduces the invalid record or justify a global flag change.
