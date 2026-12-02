// SPDX-License-Identifier: MIT
/* fwm_check <pubkey.bin (65 bytes)> <min_security_counter> <image.fwm> */
#include "fwm.h"
#include <stdio.h>
#include <stdlib.h>

static unsigned char *slurp(const char *p, size_t *n)
{
	FILE *f = fopen(p, "rb");
	if (!f) { perror(p); exit(2); }
	fseek(f, 0, SEEK_END);
	long sz = ftell(f);
	rewind(f);
	unsigned char *b = malloc(sz ? (size_t)sz : 1);
	*n = fread(b, 1, (size_t)sz, f);
	fclose(f);
	return b;
}

int main(int argc, char **argv)
{
	if (argc != 4) {
		fprintf(stderr, "usage: %s pubkey.bin min_counter image.fwm\n", argv[0]);
		return 2;
	}
	size_t kn, n;
	unsigned char *key = slurp(argv[1], &kn), *img = slurp(argv[3], &n);
	struct fwm_trust t = { key, kn };
	struct fwm_info info;
	enum fwm_err e = fwm_verify(img, n, &t, (uint32_t)strtoul(argv[2], NULL, 0), &info);
	if (e == FWM_OK)
		printf("OK version %u.%u.%u counter %u payload %zu bytes\n", info.hdr.ver_major,
		       info.hdr.ver_minor, info.hdr.ver_revision, info.hdr.security_counter, info.payload_len);
	else
		printf("REJECT %s\n", fwm_strerror(e));
	free(key);
	free(img);
	return e == FWM_OK ? 0 : 1;
}
