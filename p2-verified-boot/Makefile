CC ?= cc
CFLAGS ?= -O2 -g -Wall -Wextra -Wconversion -std=c11
LDLIBS = -lcrypto
SRC = src/fwm.c src/crypto_openssl.c

all: fwm_check

fwm_check: $(SRC) src/fwm_check.c src/fwm.h
	$(CC) $(CFLAGS) -o $@ $(SRC) src/fwm_check.c $(LDLIBS)

test: fwm_check
	sh tests/run_tests.sh

fuzz/trust_anchor.h: tests/keys/test.pub.bin
	python3 tools/fwm_sign.py pubkey-c $< > $@

tests/keys/test.pub.bin:
	python3 tools/fwm_sign.py keygen tests/keys/test

fuzz: fuzz/trust_anchor.h
	clang -O1 -g -fsanitize=fuzzer,address,undefined -o fuzz_fwm fuzz/fuzz_fwm.c $(SRC) $(LDLIBS)

clean:
	rm -f fwm_check fuzz_fwm
.PHONY: all test clean fuzz
