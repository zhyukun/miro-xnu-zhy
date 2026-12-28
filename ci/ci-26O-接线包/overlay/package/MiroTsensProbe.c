// SPDX-License-Identifier: BSD-2-Clause-Patent
// MiroTsensProbe.c - read-only on-device TSENS snapshot probe for miro.
//
// Runs once from BootLog's writer thread and only when the boot command line carries
// tsens=<stage> (1: cluster 0, 2: + cluster 1, 3: + GPU).  It only maps the three TSENS
// register blocks and reads their status words through MiroTsens; no thresholds, thermal
// trips, SCMI doorbells or clock/power registers are written.
#include <stdint.h>

#include <pexpert/pexpert.h>
#include <arm/machine_routines.h>

#include "MiroTsens.h"

#define MIRO_TSENS_MAP_SIZE 0x1000u

struct miro_tsens_maps {
	uintptr_t base[3];
};

static bool
miro_tsens_read32(void *ctx, uint32_t addr, uint32_t *value)
{
	struct miro_tsens_maps *maps = ctx;
	const uint32_t phys[3] = { MT_TSENS0_BASE, MT_TSENS1_BASE, MT_TSENS2_BASE };

	if (value == 0) {
		return false;
	}
	for (unsigned i = 0; i < 3; ++i) {
		if (addr >= phys[i] && addr - phys[i] + 4u <= MIRO_TSENS_MAP_SIZE &&
		    maps->base[i] != 0) {
			*value = *(volatile uint32_t *) (maps->base[i] + (addr - phys[i]));
			return true;
		}
	}
	return false;
}

void
miro_tsens_probe(void)
{
	unsigned stage = 0;
	struct miro_tsens_maps maps = { { 0, 0, 0 } };
	struct mt_ops ops = { miro_tsens_read32 };

	if (!PE_parse_boot_argn("tsens", &stage, sizeof(stage)) || stage == 0) {
		return;
	}
	if (stage > 3) {
		stage = 3;
	}
	maps.base[0] = ml_io_map((vm_offset_t) MT_TSENS0_BASE, MIRO_TSENS_MAP_SIZE);
	kprintf("MiroTsens: stage=%u tsens0=%p\n", stage, (void *) maps.base[0]);
	if (stage >= 2) {
		maps.base[1] = ml_io_map((vm_offset_t) MT_TSENS1_BASE, MIRO_TSENS_MAP_SIZE);
		kprintf("MiroTsens: tsens1=%p\n", (void *) maps.base[1]);
	}
	if (stage >= 3) {
		maps.base[2] = ml_io_map((vm_offset_t) MT_TSENS2_BASE, MIRO_TSENS_MAP_SIZE);
		kprintf("MiroTsens: tsens2=%p\n", (void *) maps.base[2]);
	}

	for (unsigned group = 0; group < stage; ++group) {
		const struct mt_group_desc *desc = mt_group(group);
		struct mt_group_reading reading;
		int rc;

		if (maps.base[group] == 0 || desc == 0) {
			kprintf("MiroTsens: group %u not mapped; skipped\n", group);
			continue;
		}
		rc = mt_read_group(&ops, &maps, group, &reading);
		kprintf("MiroTsens: %s rc=%d any=%u raw=%04x invalid=%04x hottest=%d.%dC\n",
		        desc->name, rc, reading.any ? 1u : 0u, reading.raw_mask,
		        reading.invalid_mask, reading.hottest_tenths / 10,
		        reading.hottest_tenths >= 0 ? reading.hottest_tenths % 10
		                                    : -(reading.hottest_tenths % 10));
		for (unsigned s = desc->first; s <= desc->last; ++s) {
			int32_t v = reading.per_sensor[s];
			if (v == MT_NO_READING) {
				kprintf("MiroTsens: %s sensor %u = invalid\n", desc->name, s);
			} else {
				kprintf("MiroTsens: %s sensor %u = %d.%dC\n", desc->name, s,
				        v / 10, v >= 0 ? v % 10 : -(v % 10));
			}
		}
	}
}