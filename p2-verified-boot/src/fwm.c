// SPDX-License-Identifier: MIT
#include "fwm.h"
#include "fwm_crypto.h"
#include <string.h>

static uint16_t rd16(const uint8_t *p) { return (uint16_t)(p[0] | p[1] << 8); }
static uint32_t rd32(const uint8_t *p)
{
	return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

/* Constant-time compare so a mismatch position doesn't leak through timing. */
static int ct_equal(const uint8_t *a, const uint8_t *b, size_t n)
{
	uint8_t d = 0;
	for (size_t i = 0; i < n; i++)
		d |= a[i] ^ b[i];
	return d == 0;
}

static void parse_header(const uint8_t *p, struct fwm_header *h)
{
	h->magic = rd32(p);
	h->hdr_size = rd16(p + 4);
	h->tlv_size = rd16(p + 6);
	h->img_size = rd32(p + 8);
	h->security_counter = rd32(p + 12);
	h->ver_major = p[16];
	h->ver_minor = p[17];
	h->ver_revision = rd16(p + 18);
	h->load_addr = rd32(p + 20);
	h->flags = rd32(p + 24);
	h->reserved = rd32(p + 28);
}

enum fwm_err fwm_verify(const uint8_t *buf, size_t len, const struct fwm_trust *trust,
			uint32_t min_security_counter, struct fwm_info *out)
{
	struct fwm_header h;
	const uint8_t *hash = NULL, *keyhash = NULL, *sig = NULL;
	size_t sig_len = 0;
	uint8_t digest[32], key_digest[32];

	if (out) *out = (struct fwm_info){0};
	if (!buf || !trust || !trust->pubkey || trust->pubkey_len != 65 || trust->pubkey[0] != 4)
		return FWM_E_CRYPTO;
	if (len < FWM_HDR_SIZE)
		return FWM_E_TRUNCATED;
	parse_header(buf, &h);
	if (h.magic != FWM_MAGIC)
		return FWM_E_MAGIC;
	if (h.hdr_size != FWM_HDR_SIZE)
		return FWM_E_HDR_SIZE;
	if (h.reserved != 0 || h.flags != 0)
		return FWM_E_RESERVED;
	if (!h.img_size || h.tlv_size == 0 || h.tlv_size > FWM_MAX_TLV_AREA)
		return FWM_E_SIZES;
	/* 64-bit sum: no wraparound from attacker-chosen sizes. */
	if ((uint64_t)h.hdr_size + h.img_size + h.tlv_size != (uint64_t)len)
		return FWM_E_SIZES;

	const uint8_t *tlv = buf + h.hdr_size + h.img_size;
	size_t off = 0;
	while (off < h.tlv_size) {
		if (h.tlv_size - off < 4)
			return FWM_E_TLV_FORMAT;
		uint16_t type = rd16(tlv + off), tlen = rd16(tlv + off + 2);
		off += 4;
		if (tlen > h.tlv_size - off)
			return FWM_E_TLV_FORMAT;
		const uint8_t *v = tlv + off;
		switch (type) {
		case FWM_TLV_SHA256:
			if (tlen != 32) return FWM_E_TLV_FORMAT;
			if (hash) return FWM_E_TLV_DUP;
			hash = v;
			break;
		case FWM_TLV_KEYHASH:
			if (tlen != 32) return FWM_E_TLV_FORMAT;
			if (keyhash) return FWM_E_TLV_DUP;
			keyhash = v;
			break;
		case FWM_TLV_SIG:
			if (tlen < 8 || tlen > FWM_MAX_SIG_LEN) return FWM_E_TLV_FORMAT;
			if (sig) return FWM_E_TLV_DUP;
			sig = v;
			sig_len = tlen;
			break;
		default:
			return FWM_E_TLV_FORMAT; /* strict: unknown TLVs are rejected */
		}
		off += tlen;
	}
	if (!hash || !keyhash || !sig)
		return FWM_E_TLV_MISSING;

	if (fwm_sha256(buf, h.hdr_size, buf + h.hdr_size, h.img_size, digest))
		return FWM_E_CRYPTO;
	if (!ct_equal(digest, hash, 32))
		return FWM_E_HASH;
	if (fwm_sha256(trust->pubkey, trust->pubkey_len, NULL, 0, key_digest))
		return FWM_E_CRYPTO;
	if (!ct_equal(key_digest, keyhash, 32))
		return FWM_E_KEY;
	int ok = fwm_ecdsa_p256_verify(trust->pubkey, trust->pubkey_len, digest, sig, sig_len);
	if (ok < 0)
		return FWM_E_CRYPTO;
	if (ok != 1)
		return FWM_E_SIG;
	/* Rollback check last: only a genuinely signed image can tell us its counter. */
	if (h.security_counter < min_security_counter)
		return FWM_E_ROLLBACK;

	if (out) {
		out->hdr = h;
		out->payload = buf + h.hdr_size;
		out->payload_len = h.img_size;
	}
	return FWM_OK;
}

const char *fwm_strerror(enum fwm_err e)
{
	static const char *const s[] = {
		"ok", "truncated", "bad magic", "bad header size", "size fields don't add up",
		"malformed TLV", "duplicate TLV", "missing TLV", "hash mismatch",
		"signed by an untrusted key", "bad signature", "rollback: security counter too low",
		"reserved field set", "crypto error",
	};
	return (unsigned)e < sizeof(s) / sizeof(s[0]) ? s[e] : "unknown";
}
