// SPDX-License-Identifier: MIT
/* fwm_check <pubkey.bin (65 bytes)> <min_security_counter> <image.fwm> */
#include "fwm.h"
#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

static unsigned char *slurp(const char *p, size_t *n)
{
	FILE *f = fopen(p, "rb");
	if (!f) { perror(p); exit(2); }
	if (fseek(f, 0, SEEK_END) != 0) { perror(p); exit(2); }
	long sz = ftell(f);
	if (sz < 0 || (uintmax_t)sz > SIZE_MAX || fseek(f, 0, SEEK_SET) != 0) {
		fprintf(stderr, "cannot determine size of %s\n", p);
		exit(2);
	}
	unsigned char *b = malloc(sz ? (size_t)sz : 1);
	if (!b) { perror("malloc"); exit(2); }
	*n = fread(b, 1, (size_t)sz, f);
	if (*n != (size_t)sz || fgetc(f) != EOF || ferror(f)) {
		fprintf(stderr, "incomplete or changing file: %s\n", p);
		exit(2);
	}
	fclose(f);
	return b;
}

int main(int argc, char **argv)
{
	if (argc != 4) {
		fprintf(stderr, "usage: %s pubkey.bin min_counter image.fwm\n", argv[0]);
		return 2;
	}
	char *end;
	errno = 0;
	uintmax_t floor = strtoumax(argv[2], &end, 0);
	if (argv[2][0] < '0' || argv[2][0] > '9' || *end || errno || floor > UINT32_MAX) {
		fprintf(stderr, "invalid minimum counter: %s\n", argv[2]);
		return 2;
	}
	size_t kn, n;
	unsigned char *key = slurp(argv[1], &kn), *img = slurp(argv[3], &n);
	struct fwm_trust t = { key, kn };
	struct fwm_info info;
	enum fwm_err e = fwm_verify(img, n, &t, (uint32_t)floor, &info);
	if (e == FWM_OK)
		printf("OK version %u.%u.%u counter %u payload %zu bytes\n", info.hdr.ver_major,
		       info.hdr.ver_minor, info.hdr.ver_revision, info.hdr.security_counter, info.payload_len);
	else
		printf("REJECT %s\n", fwm_strerror(e));
	free(key);
	free(img);
	return e == FWM_OK ? 0 : 1;
}
