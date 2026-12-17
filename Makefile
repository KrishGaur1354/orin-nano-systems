POWER = p1-jetson-energy-dvfs
BOOT = p2-verified-boot
KWS = p3-zephyr-spe-kws/kws
.PHONY: check demo live r5 clean

check:
	$(MAKE) -C $(POWER)/sampler
	python3 -m unittest discover -s $(POWER)/test -v
	python3 $(POWER)/tools/scope.py --once
	$(MAKE) -C $(BOOT) test
	$(CC) -std=c11 -O2 -Wall -Wextra -Werror $(KWS)/stream.c $(KWS)/test_stream.c -o test_stream
	./test_stream

r5:
	clang --target=arm-none-eabi -mcpu=cortex-r5 -marm -ffreestanding -Os -std=c11 -Wall -Wextra -Werror -c $(KWS)/stream.c -o stream.o
	size stream.o

demo:
	python3 $(POWER)/tools/scope.py

live:
	$(MAKE) -C $(POWER)/sampler
	python3 $(POWER)/tools/scope.py --live

clean:
	$(MAKE) -C $(POWER)/sampler clean
	$(MAKE) -C $(BOOT) clean
	rm -f test_stream stream.o
