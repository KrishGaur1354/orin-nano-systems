CC ?= gcc
CFLAGS ?= -O2 -Wall -Wextra -std=c11 -Wno-format-truncation
jpower: jpower.c
	$(CC) $(CFLAGS) -o $@ $<
clean:
	rm -f jpower
.PHONY: clean
