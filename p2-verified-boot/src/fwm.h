/* SPDX-License-Identifier: MIT */
/*
 * fwm: a small signed firmware-image format and its verifier.
 *
 * Image layout:  [32-byte header][image payload][TLV area]
 * TLVs: SHA-256 of header+payload, SHA-256 of the signing public key,
 * ECDSA P-256 signature (DER) over that SHA-256 digest.
 * The verifier checks structure, hash, signer identity, signature and an
 * anti-rollback security counter, in that order, and fails closed.
 *
 * Crypto is behind fwm_crypto.h so the same parser runs on a host (OpenSSL)
 * or on a microcontroller (mbedTLS / TinyCrypt).
 */
#ifndef FWM_H
#define FWM_H
#include <stddef.h>
#include <stdint.h>

#define FWM_MAGIC        0x314D5746u /* "FWM1" little-endian */
#define FWM_HDR_SIZE     32u
#define FWM_TLV_SHA256   0x10u
#define FWM_TLV_KEYHASH  0x20u
#define FWM_TLV_SIG      0x30u
#define FWM_MAX_TLV_AREA 512u
#define FWM_MAX_SIG_LEN  72u

struct fwm_header {            /* all fields little-endian on the wire */
	uint32_t magic;
	uint16_t hdr_size;
	uint16_t tlv_size;
	uint32_t img_size;
	uint32_t security_counter;
	uint8_t  ver_major;
	uint8_t  ver_minor;
	uint16_t ver_revision;
	uint32_t load_addr;
	uint32_t flags;
	uint32_t reserved;
};

enum fwm_err {
	FWM_OK = 0,
	FWM_E_TRUNCATED,
	FWM_E_MAGIC,
	FWM_E_HDR_SIZE,
	FWM_E_SIZES,
	FWM_E_TLV_FORMAT,
	FWM_E_TLV_DUP,
	FWM_E_TLV_MISSING,
	FWM_E_HASH,
	FWM_E_KEY,
	FWM_E_SIG,
	FWM_E_ROLLBACK,
	FWM_E_RESERVED,
	FWM_E_CRYPTO,
};

struct fwm_trust {
	const uint8_t *pubkey;   /* uncompressed P-256 point: 0x04 || X || Y */
	size_t pubkey_len;       /* 65 */
};

struct fwm_info {
	struct fwm_header hdr;
	const uint8_t *payload;
	size_t payload_len;
};

enum fwm_err fwm_verify(const uint8_t *buf, size_t len, const struct fwm_trust *trust,
			uint32_t min_security_counter, struct fwm_info *out);
const char *fwm_strerror(enum fwm_err e);

#endif
