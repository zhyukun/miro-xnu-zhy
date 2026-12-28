/* SPDX-License-Identifier: BSD-2-Clause-Patent
 * MiroTsens.h - pure-C TSENS status decoding for miro (M-P07).
 *
 * Reads only the status word layout K90 annibale_cpufreq.c uses:
 *   0xa0 + 4 * sensor, bits[11:0] signed tenths of a degree C, bit21 valid.
 * miro DTS groups: tsens0 (0x0c228000, 15 sensors) covers cluster0 sensors 1..14;
 * tsens1 (0x0c229000, 7 sensors) covers cluster1 sensors 1..6; tsens2 (0x0c22a000,
 * 16 sensors) covers GPU sensors 1..8.  tsens3 (0x0c22b000, 9 sensors) is audited
 * in docs but intentionally not mapped by this module.  No stale cache or thermal
 * policy is implemented here: callers get raw decoded per-sensor tenths.
 */
#ifndef MIRO_TSENS_H
#define MIRO_TSENS_H

#include <stdbool.h>
#include <stdint.h>

#define MT_TSENS0_BASE            0x0c228000u
#define MT_TSENS1_BASE            0x0c229000u
#define MT_TSENS2_BASE            0x0c22a000u
#define MT_TSENS3_BASE            0x0c22b000u
#define MT_STATUS_OFFSET          0xa0u
#define MT_STATUS_STRIDE          4u
#define MT_VALID_BIT              (1u << 21)
#define MT_VALUE_MASK             0xfffu
#define MT_MAX_SENSORS            16u
#define MT_NO_READING             (-10000)
#define MT_STALE_MS               200u
#define MT_HOT_TENTHS             900
#define MT_RELEASE_TENTHS         820
#define MT_CUT_TENTHS             950
/* miro DTS trip points in tenths: cpu0-emerg0-cfg 95000 mC, cpu0-emerg0-1 120000 mC,
 * reset-mon 125000 mC (0x17318/0x1d4c0/0x1e848). */
#define MT_MIRO_CPU_EMERG_TENTHS  950
#define MT_MIRO_CPU_EMERG1_TENTHS 1200
#define MT_MIRO_RESET_MON_TENTHS  1250
#define MT_MAX_GROUP_SENSORS      15u

#define MT_OK                     0
#define MT_ERR_PARAM             -1
#define MT_ERR_IO                -2

struct mt_ops {
	/* Read one 32-bit TSENS status register; return false on fault. */
	bool (*read32)(void *ctx, uint32_t addr, uint32_t *value);
};

struct mt_group_desc {
	const char *name;
	uint32_t base;
	uint8_t sensor_count; /* DTS #qcom,sensors (sensor numbers 0..count-1) */
	uint8_t first;        /* first sensor used by thermal-zones for this group */
	uint8_t last;         /* last sensor used by K90's group mask */
};

struct mt_group_reading {
	bool any;
	int32_t hottest_tenths;
	uint32_t raw_mask;      /* bit s set when status[s] had the valid bit */
	uint32_t invalid_mask;  /* bit s set when status[s] was read but invalid */
	int32_t per_sensor[MT_MAX_SENSORS]; /* MT_NO_READING for absent/invalid */
};

unsigned mt_group_count(void);
const struct mt_group_desc *mt_group(unsigned index);

bool mt_status_valid(uint32_t status);
int32_t mt_status_tenths(uint32_t status);

/* Read sensors first..last of a group via mt_ops, decode valid/value and pick the
 * hottest valid sensor.  On read failure returns MT_ERR_IO; the reading contains
 * whatever was decoded before the failing sensor. */
int mt_read_group(const struct mt_ops *ops, void *ctx, unsigned group,
                  struct mt_group_reading *out);

#endif /* MIRO_TSENS_H */