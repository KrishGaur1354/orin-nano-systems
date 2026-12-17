## Summary

Propagate I²C read errors when polling the INA3221 conversion-ready flag in triggered mode. A successful read with the ready bit clear still follows the existing retry policy. The register helper now decodes its receive buffer only after the transfer succeeds.

Previously, injecting `-EIO` on every mask/enable read resulted in ten polls followed by `-EFAULT`. A single failed read followed by a successful one could make the fetch report success. This change returns the first transport error to the caller. A sensor that remains busy still reaches the existing timeout.

## Verification

- Built Zephyr at `d136fb1bb1c5` on an AArch64 Jetson Orin Nano with GCC 11.4.0 and binutils 2.38.
- Reproduced the failing assertion with the unmodified driver. The busy-then-ready control passed.
- Both ztests passed with the change. The injected read error returned `-EIO` after one status read and no voltage read.
- Tested with an emulated I²C target. No physical bus fault injection was performed.

```sh
export ZEPHYR_TOOLCHAIN_VARIANT=host
west twister -p native_sim/native/64 -T zephyr/tests/drivers/sensor/ina3221 -j 4 -i -x EXTRA_CFLAGS=-fno-unwind-tables
```

The extra flag works around the AArch64 host issue tracked in #126875. It is not part of the change.
