/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * A single virtual INA3221. Linux owns the physical I2C controller.
 * Probe the public Zephyr sensor API with a controlled readiness sequence.
 */
#include <stdlib.h>
#include <nsi_main.h>
#include <zephyr/drivers/emul.h>
#include <zephyr/drivers/i2c.h>
#include <zephyr/drivers/i2c_emul.h>
#include <zephyr/drivers/sensor.h>
#include <zephyr/kernel.h>
#include <zephyr/sys/byteorder.h>

#define MONITOR DT_NODELABEL(ina3221)

enum scenario {
	READY,
	BUSY_ONCE,
	BUS_ERROR,
	TRANSIENT_ERROR,
	STUCK_BUSY,
	RECOVERY,
};

static struct {
	enum scenario scenario;
	uint16_t config;
	uint16_t voltage;
	uint8_t polls;
	uint8_t reads;
} chip;

static int init_chip(const struct emul *emul, const struct device *parent)
{
	return 0;
}

static int transfer(const struct emul *emul, struct i2c_msg *msgs, int count, int addr)
{
	uint16_t word;

	if (count == 1 && msgs[0].len == 3 && msgs[0].buf[0] == 0) {
		chip.config = sys_get_be16(msgs[0].buf + 1);
		return 0;
	}
	if (count != 2 || msgs[0].len != 1 || msgs[1].len != 2 ||
	    (msgs[0].flags & I2C_MSG_READ) || !(msgs[1].flags & I2C_MSG_READ)) {
		return -EIO;
	}
	switch (msgs[0].buf[0]) {
	case 0xfe:
		word = 0x5449;
		break;
	case 0xff:
		word = 0x3220;
		break;
	case 0x00:
		word = chip.config;
		break;
	case 0x0f:
		chip.polls++;
		if (chip.scenario == BUS_ERROR ||
		    (chip.scenario == TRANSIENT_ERROR && chip.polls == 1)) {
			return -EIO;
		}
		word = (chip.scenario == STUCK_BUSY ||
			(chip.scenario == BUSY_ONCE && chip.polls == 1)) ? 0 : BIT(0);
		break;
	case 0x02:
		chip.reads++;
		word = chip.voltage;
		break;
	default:
		return -EIO;
	}
	sys_put_be16(word, msgs[1].buf);
	return 0;
}

static struct i2c_emul_api api = {.transfer = transfer};

EMUL_DT_DEFINE(MONITOR, init_chip, NULL, NULL, &api, NULL);

int main(void)
{
	const struct device *dev = DEVICE_DT_GET(MONITOR);
	const char *input = getenv("VDD_IN_MV");
	char *end;

	if (!device_is_ready(dev) || input == NULL) {
		nsi_exit(2);
	}

	long mv = strtol(input, &end, 10);

	if (end == input || *end != '\0' || mv <= 0 || mv > 26000 || mv % 8 != 0) {
		nsi_exit(2);
	}
	chip.voltage = (uint16_t)((mv / 8) << 3);
	for (int i = READY; i <= RECOVERY; ++i) {
		struct sensor_value sample;
		int32_t measured = -1;

		chip.scenario = i;
		chip.polls = 0;
		chip.reads = 0;
		int64_t start = k_uptime_get();
		int rc = sensor_sample_fetch_chan(dev, SENSOR_CHAN_VOLTAGE);
		int64_t elapsed = k_uptime_get() - start;

		if (rc == 0) {
			rc = sensor_channel_get(dev, SENSOR_CHAN_VOLTAGE, &sample);
			if (rc == 0) {
				measured = sensor_value_to_milli(&sample);
			}
		}
		printk("RAIL %d %d %u %u %d %lld\n", i, rc, chip.polls, chip.reads,
		       measured, (long long)elapsed);
	}
	nsi_exit(0);
}
