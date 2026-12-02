# Out-of-tree build against the running kernel's headers.
# On JetPack 6 the headers ship with the image; /lib/modules/$(uname -r)/build
# should already point at them.
obj-m := inferboost.o
KDIR ?= /lib/modules/$(shell uname -r)/build

all:
	$(MAKE) -C $(KDIR) M=$(CURDIR) modules
clean:
	$(MAKE) -C $(KDIR) M=$(CURDIR) clean
