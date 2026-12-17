# Verified boot chain: signed images, anti-rollback, fuzzing

Two layers:

1. **`src/` fwm verifier (done, tested):** a small signed firmware-image format
   and a fail-closed verifier in C. It checks structure (overflow-safe sizes,
   strict TLV parsing), SHA-256 of header plus payload, the signer's key hash,
   the ECDSA P-256 signature and an anti-rollback security counter. Crypto sits
   behind `fwm_crypto.h` (OpenSSL on the host; mbedTLS or TinyCrypt on an MCU).
2. **`zephyr/` MCUboot chain (config only, not built yet):** Zephyr plus MCUboot
   with ECDSA P-256 signing and downgrade prevention, for a real board.

Tested so far (in a Linux container and on a Jetson Orin Nano, aarch64): 9 end-to-end tests pass (valid image,
rollback, untrusted key, tampered payload, header, signature, truncation,
corrupted TLV length), and the libFuzzer + ASan + UBSan harness ran 38 million
inputs in 2 minutes with no crash.

The expanded suite ran on Jetson Linux aarch64 on 17 December 2026. All
10 image checks and 6 malformed floor arguments passed. The MCUboot stage
still requires a separate microcontroller target.

## Run it (any Linux machine, the Nano included)

```
sudo apt install libssl-dev clang python3-cryptography   # Nano: clang may need libclang-rt-dev too
make && make test
make fuzz
mkdir -p corpus && head -c 300 /dev/urandom > /tmp/a.bin
python3 tools/fwm_sign.py sign tests/keys/test.pem /tmp/a.bin corpus/seed.fwm --counter 1
./fuzz_fwm -max_total_time=600 corpus/
```

## Board for layer 2

Your RP2040 board has no hardware secure boot, so MCUboot there is a software
chain of trust only. A Raspberry Pi Pico 2 (RP2350) verifies signed images in
its boot ROM with keys in OTP, which gives a hardware root of trust. Check
Zephyr's current board list and MCUboot support for the board you pick before
buying; OTP key programming on the RP2350 is permanent.

Build (once the board is chosen):
```
west build -b <board> --sysbuild path/to/app -- -DSB_CONF_FILE=$(pwd)/zephyr/sysbuild.conf
```

## Trust boundary

Assume an update source can replace all bytes in the image. The verifier,
the provisioned public key and the monotonic counter floor must remain
trusted. The CLI reads the latter two from its caller for testing. It has
no tamper-resistant storage and never persists a new floor.

The fixed header and nonempty payload are hashed together. The TLV area
supplies the digest, key identifier and signature. The implementation rejects
duplicate or unknown records, reserved flags and inconsistent lengths.
Only after signature verification is the authenticated counter compared
with the floor. Equality permits reinstalling the same security generation.
Failures clear the output structure. The CLI exits 0 for verification, 1
for rejection and 2 for invalid arguments or file errors.

A bootloader still needs to validate destination addresses against its
memory map, protect the image between verification and execution, and
commit a new counter safely after a successful update. This prototype
does not implement boot selection, key rotation or power-loss recovery.
