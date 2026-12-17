#!/usr/bin/env python3
"""Key generation and image signing for the fwm format (see src/fwm.h).

    python3 fwm_sign.py keygen keys/dev            # keys/dev.pem (private), keys/dev.pub.bin (65 B)
    python3 fwm_sign.py sign keys/dev.pem app.bin app.fwm --version 1.2.3 --counter 4
    python3 fwm_sign.py pubkey-c keys/dev.pub.bin > trust_anchor.h

Keep the private key off the device and out of git. Needs: pip install cryptography
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import Prehashed

MAGIC, HDR_SIZE = 0x314D5746, 32
TLV_SHA256, TLV_KEYHASH, TLV_SIG = 0x10, 0x20, 0x30


def keygen(a):
    key = ec.generate_private_key(ec.SECP256R1())
    base = Path(a.out)
    base.parent.mkdir(parents=True, exist_ok=True)
    Path(f"{base}.pem").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    Path(f"{base}.pub.bin").write_bytes(pub_bytes(key.public_key()))
    print(f"wrote {base}.pem and {base}.pub.bin")


def pub_bytes(pub):
    return pub.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def tlv(t, v):
    return struct.pack("<HH", t, len(v)) + v


def sign(a):
    key = serialization.load_pem_private_key(Path(a.key).read_bytes(), None)
    payload = Path(a.image).read_bytes()
    if not payload:
        sys.exit("refusing to sign an empty application")
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        sys.exit("expected a P-256 signing key")
    if not 0 <= a.counter <= 0xffffffff:
        sys.exit("counter must fit uint32")
    major, minor, rev = (int(x) for x in a.version.split("."))
    sig_len_max = 72
    # tlv_size is in the signed header but depends on the DER signature length
    # (70 to 72 bytes, random per signature), so re-sign until they agree.
    tlv_size = 4 + 32 + 4 + 32 + 4 + sig_len_max
    for _ in range(200):
        hdr = struct.pack("<IHHIIBBHIII", MAGIC, HDR_SIZE, tlv_size, len(payload), a.counter,
                          major, minor, rev, a.load_addr, 0, 0)
        digest = hashlib.sha256(hdr + payload).digest()
        sig = key.sign(digest, ec.ECDSA(Prehashed(hashes.SHA256())))
        tlvs = (tlv(TLV_SHA256, digest) + tlv(TLV_KEYHASH, hashlib.sha256(pub_bytes(key.public_key())).digest())
                + tlv(TLV_SIG, sig))
        if len(tlvs) == tlv_size:
            break
        tlv_size = len(tlvs)
    else:
        sys.exit("could not settle TLV size")
    Path(a.out).write_bytes(hdr + payload + tlvs)
    print(f"signed {a.image} -> {a.out}: v{a.version} counter {a.counter}, {len(payload)} B payload")


def pubkey_c(a):
    b = Path(a.pub).read_bytes()
    rows = ",\n  ".join(", ".join(f"0x{x:02x}" for x in b[i:i + 13]) for i in range(0, len(b), 13))
    print(f"/* Trust anchor: P-256 public key (uncompressed). */\n"
          f"static const unsigned char fwm_trust_pubkey[{len(b)}] = {{\n  {rows}\n}};")


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    k = sp.add_parser("keygen"); k.add_argument("out"); k.set_defaults(f=keygen)
    s = sp.add_parser("sign")
    s.add_argument("key"); s.add_argument("image"); s.add_argument("out")
    s.add_argument("--version", default="0.1.0")
    s.add_argument("--counter", type=int, default=0)
    s.add_argument("--load-addr", type=lambda x: int(x, 0), default=0)
    s.set_defaults(f=sign)
    c = sp.add_parser("pubkey-c"); c.add_argument("pub"); c.set_defaults(f=pubkey_c)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
