/* SPDX-License-Identifier: MIT */
#ifndef FWM_CRYPTO_H
#define FWM_CRYPTO_H
#include <stddef.h>
#include <stdint.h>
/* Return 0 on success. Implemented by crypto_openssl.c on the host; port to
 * mbedTLS or TinyCrypt for a microcontroller. */
int fwm_sha256(const uint8_t *a, size_t alen, const uint8_t *b, size_t blen, uint8_t out[32]);
/* Return 1 if the DER signature is valid for digest under pubkey, 0 if not, <0 on error. */
int fwm_ecdsa_p256_verify(const uint8_t *pubkey, size_t pubkey_len,
			  const uint8_t digest[32], const uint8_t *sig, size_t sig_len);
#endif
