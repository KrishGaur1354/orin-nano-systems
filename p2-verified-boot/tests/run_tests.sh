#!/bin/sh
# End-to-end checks: valid images pass, every kind of tampering is rejected.
set -eu
cd "$(dirname "$0")/.."
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
python3 tools/fwm_sign.py keygen "$W/good" >/dev/null
python3 tools/fwm_sign.py keygen "$W/evil" >/dev/null
head -c 4096 /dev/urandom > "$W/app.bin"
python3 tools/fwm_sign.py sign "$W/good.pem" "$W/app.bin" "$W/v5.fwm" --version 1.0.5 --counter 5 >/dev/null
python3 tools/fwm_sign.py sign "$W/good.pem" "$W/app.bin" "$W/v3.fwm" --version 1.0.3 --counter 3 >/dev/null
python3 tools/fwm_sign.py sign "$W/evil.pem" "$W/app.bin" "$W/evil.fwm" --version 9.9.9 --counter 99 >/dev/null

flip() { # flip one byte at offset $2 of $1 into $3
  python3 -c "import sys;b=bytearray(open(sys.argv[1],'rb').read());b[int(sys.argv[2])]^=0xff;open(sys.argv[3],'wb').write(b)" "$1" "$2" "$3"; }
flip "$W/v5.fwm" 100 "$W/payload_flip.fwm"     # payload byte
flip "$W/v5.fwm" 12 "$W/counter_flip.fwm"      # security counter in header
SZ=$(wc -c < "$W/v5.fwm")
flip "$W/v5.fwm" $((SZ - 5)) "$W/sig_flip.fwm" # inside the signature
head -c $((SZ - 10)) "$W/v5.fwm" > "$W/truncated.fwm"
flip "$W/v5.fwm" $((32 + 4096 + 2)) "$W/tlvlen.fwm" # first TLV's length field

pass=0; fail=0
check() { # expect, min_counter, file, label
  rc=0
  out=$(./fwm_check "$W/good.pub.bin" "$2" "$W/$3") || rc=$?
  if { [ "$1" = ok ] && [ $rc -eq 0 ]; } || { [ "$1" = reject ] && [ $rc -eq 1 ]; }; then
    pass=$((pass+1)); echo "pass  $4: $out"
  else
    fail=$((fail+1)); echo "FAIL  $4: $out"
  fi
}
check ok     0 v5.fwm            "valid image"
check ok     5 v5.fwm            "valid image at its own counter"
check reject 5 v3.fwm            "older signed image (rollback)"
check reject 0 evil.fwm          "signed by an untrusted key"
check reject 0 payload_flip.fwm  "payload tampered"
check reject 0 counter_flip.fwm  "header tampered"
check reject 0 sig_flip.fwm      "signature tampered"
check reject 0 truncated.fwm     "truncated"
check reject 0 tlvlen.fwm        "TLV length corrupted"
for floor in '' -1 4294967296 3junk ' 5' 0x100000000; do
  rc=0
  ./fwm_check "$W/good.pub.bin" "$floor" "$W/v5.fwm" 2>/dev/null || rc=$?
  [ "$rc" = 2 ] || { echo "invalid counter accepted: $floor"; exit 1; }
done
echo "pass  6 malformed counter arguments"
check reject 0xffffffff v5.fwm "maximum counter is valid and enforced"
echo "$pass passed, $fail failed"
[ $fail -eq 0 ]
