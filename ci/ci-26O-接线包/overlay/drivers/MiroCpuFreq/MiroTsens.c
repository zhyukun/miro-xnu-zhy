/* SPDX-License-Identifier: BSD-2-Clause-Patent
 * MiroTsens.c - pure-C TSENS status decoding (M-P07).
 */
#include "MiroTsens.h"

#include <stddef.h>
#include <string.h>

static const struct mt_group_desc mt_groups[] = {
	{ "cluster 0", MT_TSENS0_BASE, 15u, 1u, 14u },
	{ "cluster 1", MT_TSENS1_BASE, 7u, 1u, 6u },
	{ "GPU", MT_TSENS2_BASE, 16u, 1u, 8u },
};

unsigned
mt_group_count(void)
{
	return sizeof(mt_groups) / sizeof(mt_groups[0]);
}

const struct mt_group_desc *
mt_group(unsigned index)
{
	return index < mt_group_count() ? &mt_groups[index] : NULL;
}

bool
mt_status_valid(uint32_t status)
{
	return (status & MT_VALID_BIT) != 0;
}

int32_t
mt_status_tenths(uint32_t status)
{
	uint32_t raw = status & MT_VALUE_MASK;
	return raw >= 0x800u ? (int32_t)raw - 4096 : (int32_t)raw;
}

int
mt_read_group(const struct mt_ops *ops, void *ctx, unsigned group,
              struct mt_group_reading *out)
{
	if (ops == NULL || ops->read32 == NULL || out == NULL) {
		return MT_ERR_PARAM;
	}
	const struct mt_group_desc *desc = mt_group(group);
	if (desc == NULL) {
		return MT_ERR_PARAM;
	}

	memset(out, 0, sizeof(*out));
	out->hottest_tenths = MT_NO_READING;
	for (unsigned i = 0; i < MT_MAX_SENSORS; i++) {
		out->per_sensor[i] = MT_NO_READING;
	}

	for (unsigned sensor = desc->first; sensor <= desc->last; sensor++) {
		uint32_t addr = desc->base + MT_STATUS_OFFSET + MT_STATUS_STRIDE * sensor;
		uint32_t status = 0;
		if (!ops->read32(ctx, addr, &status)) {
			return MT_ERR_IO;
		}
		if (!mt_status_valid(status)) {
			out->invalid_mask |= 1u << sensor;
			continue;
		}
		int32_t tenths = mt_status_tenths(status);
		out->raw_mask |= 1u << sensor;
		out->per_sensor[sensor] = tenths;
		if (!out->any || tenths > out->hottest_tenths) {
			out->hottest_tenths = tenths;
			out->any = true;
		}
	}
	return MT_OK;
}