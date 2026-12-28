/* SPDX-License-Identifier: BSD-2-Clause-Patent
 * MiroSpmi.c - read-only SPMI PMIC arbiter v7 implementation for miro.
 */
#include "MiroSpmi.h"

#include <string.h>

static int
ms_window_check(const struct ms_window *w)
{
	if (w == NULL || w->size == 0) {
		return MS_ERR_PARAM;
	}
	if (w->rd == NULL) {
		if (w->base == NULL || (w->size & 3u) != 0) {
			return MS_ERR_PARAM;
		}
	}
	return MS_OK;
}

static int
ms_win_read(const struct ms_window *w, uint32_t off, uint32_t *value)
{
	if (w == NULL || value == NULL || (off & 3u) != 0 || w->size < 4u ||
	    off > w->size - 4u) {
		return MS_ERR_PARAM;
	}
	if (w->rd != NULL) {
		*value = w->rd(w->ctx, off);
		return MS_OK;
	}
	if (w->base == NULL) {
		return MS_ERR_IO;
	}
	*value = w->base[off / 4u];
	return MS_OK;
}

static int
ms_win_write(struct ms_window *w, uint32_t off, uint32_t value)
{
	if (w == NULL || (off & 3u) != 0 || w->size < 4u || off > w->size - 4u) {
		return MS_ERR_PARAM;
	}
	if (w->wr != NULL) {
		return w->wr(w->ctx, off, value) == 0 ? MS_OK : MS_ERR_IO;
	}
	if (w->base == NULL) {
		return MS_ERR_READONLY;
	}
	w->base[off / 4u] = value;
	return MS_OK;
}

int
ms_window_mmio(struct ms_window *w, volatile void *base, uint32_t size)
{
	if (w == NULL || base == NULL || size == 0) {
		return MS_ERR_PARAM;
	}
	memset(w, 0, sizeof(*w));
	w->base = (volatile uint32_t *)base;
	w->size = size;
	return MS_OK;
}

int
ms_window_ops(struct ms_window *w, void *ctx, uint32_t size,
              uint32_t (*rd)(void *ctx, uint32_t off),
              int (*wr)(void *ctx, uint32_t off, uint32_t value))
{
	if (w == NULL || rd == NULL || size == 0) {
		return MS_ERR_PARAM;
	}
	memset(w, 0, sizeof(*w));
	w->ctx = ctx;
	w->size = size;
	w->rd = rd;
	w->wr = wr;
	return MS_OK;
}

int
ms_arbiter_attach(struct ms_arbiter *arbiter,
                  const struct ms_window *core,
                  const struct ms_window *cnfg,
                  const struct ms_window *obsrvr,
                  uint32_t system)
{
	uint32_t version = 0, features = 0, channels;
	int rc;

	if (arbiter == NULL || ms_window_check(core) != MS_OK ||
	    ms_window_check(cnfg) != MS_OK || ms_window_check(obsrvr) != MS_OK) {
		return MS_ERR_PARAM;
	}
	/* The observer window is split into 0x8000-byte per-system slices. */
	if (system > 0xfu ||
	    (uint64_t)system * MS_ARB_OBSRV_SYSTEM_STRIDE + MS_ARB_OBSRV_SYSTEM_STRIDE >
	        obsrvr->size) {
		return MS_ERR_PARAM;
	}

	memset(arbiter, 0, sizeof(*arbiter));
	arbiter->core = *core;
	arbiter->cnfg = *cnfg;
	arbiter->obsrvr = *obsrvr;
	arbiter->system = system;

	rc = ms_win_read(&arbiter->core, MS_ARB_VERSION, &version);
	if (rc != MS_OK) {
		return rc;
	}
	rc = ms_win_read(&arbiter->core, MS_ARB_FEATURES, &features);
	if (rc != MS_OK) {
		return rc;
	}
	if (version < MS_ARB_VERSION_7) {
		return MS_ERR_VERSION;
	}
	channels = features & MS_ARB_CHANNEL_MASK;
	if (channels == 0) {
		return MS_ERR_CHANNELS;
	}
	if (channels > MS_ARB_MAX_CHANNELS) {
		channels = MS_ARB_MAX_CHANNELS;
	}
	/* The per-system viewer has 0x8000 / 0x20 = 1024 channel slots. */
	if (channels > MS_ARB_OBSRV_SYSTEM_STRIDE / MS_ARB_OBSRV_CHANNEL_STRIDE) {
		channels = MS_ARB_OBSRV_SYSTEM_STRIDE / MS_ARB_OBSRV_CHANNEL_STRIDE;
	}
	arbiter->version = version;
	arbiter->channels = channels;
	arbiter->ready = true;
	return MS_OK;
}

int
ms_arbiter_set_lock(struct ms_arbiter *arbiter, void *ctx,
                    void (*lock)(void *ctx), void (*unlock)(void *ctx))
{
	if (arbiter == NULL || (lock == NULL) != (unlock == NULL)) {
		return MS_ERR_PARAM;
	}
	arbiter->lock_ctx = ctx;
	arbiter->lock = lock;
	arbiter->unlock = unlock;
	return MS_OK;
}

int
ms_find_channel(struct ms_arbiter *arbiter, uint16_t ppid, uint8_t function,
                struct ms_channel *out)
{
	bool found = false, best_exact = false, best_ours = false;

	if (arbiter == NULL || out == NULL || !arbiter->ready) {
		return MS_ERR_PARAM;
	}
	memset(out, 0, sizeof(*out));
	out->function = function;
	for (uint32_t n = 0; n < arbiter->channels; n++) {
		uint32_t map = 0, owner_reg = 0;
		uint16_t entry_ppid;
		uint8_t owner;
		bool exact, ours;
		int rc;

		rc = ms_win_read(&arbiter->core, MS_APID_MAP(n), &map);
		if (rc != MS_OK) {
			return rc;
		}
		if (map == 0) {
			continue;
		}
		entry_ppid = (uint16_t)((map >> 8) & 0xfffu);
		if ((entry_ppid & 0xffu) != function) {
			continue;
		}
		rc = ms_win_read(&arbiter->cnfg, MS_APID_OWNER(n), &owner_reg);
		if (rc != MS_OK) {
			return rc;
		}
		owner = (uint8_t)(owner_reg & MS_APID_OWNER_MASK);
		exact = (entry_ppid == ppid);
		ours = (owner == arbiter->system);
		/* Same choice as the K90 bring-up: exact ppid first, then a channel owned by
		 * our system, otherwise keep the first candidate. */
		if (!found || (exact && !best_exact) ||
		    (exact == best_exact && ours && !best_ours)) {
			found = true;
			best_exact = exact;
			best_ours = ours;
			out->found = true;
			out->exact = exact;
			out->channel = (uint16_t)n;
			out->ppid = entry_ppid;
			out->owner = owner;
		}
	}
	return found ? MS_OK : MS_ERR_CHANNEL;
}

int
ms_read(struct ms_arbiter *arbiter, const struct ms_channel *channel,
        uint8_t reg, uint8_t *bytes, uint32_t count, uint32_t max_polls)
{
	uint32_t base_off, cmd, status = 0, data0 = 0, data1 = 0;
	uint32_t limit, polls = 0;
	int rc = MS_OK;
	bool locked = false;

	if (arbiter == NULL || !arbiter->ready || channel == NULL || !channel->found ||
	    bytes == NULL || count == 0 || count > MS_READ_MAX_BYTES ||
	    channel->channel >= arbiter->channels) {
		return MS_ERR_PARAM;
	}
	base_off = arbiter->system * MS_ARB_OBSRV_SYSTEM_STRIDE +
	           (uint32_t)channel->channel * MS_ARB_OBSRV_CHANNEL_STRIDE;
	if ((uint64_t)base_off + MS_ARB_OBSRV_CHANNEL_STRIDE > arbiter->obsrvr.size) {
		return MS_ERR_PARAM;
	}

	cmd = ((uint32_t)(count > 4u ? MS_CMD_OPC_EXT_READL : MS_CMD_OPC_EXT_READ) << 27) |
	      ((uint32_t)reg << 4) | (count - 1u);
	limit = max_polls != 0 ? max_polls : MS_READ_DEFAULT_POLLS;

	if (arbiter->lock != NULL) {
		arbiter->lock(arbiter->lock_ctx);
		locked = true;
	}
	rc = ms_win_write(&arbiter->obsrvr, base_off + MS_CH_CMD, cmd);
	if (rc == MS_OK) {
		do {
			rc = ms_win_read(&arbiter->obsrvr, base_off + MS_CH_STATUS, &status);
			polls++;
			if (rc != MS_OK || (status & MS_STATUS_DONE) != 0) {
				break;
			}
		} while (polls < limit);
		if (rc == MS_OK) {
			if ((status & MS_STATUS_DONE) == 0) {
				rc = MS_ERR_TIMEOUT;
			} else if ((status & MS_STATUS_DENIED) != 0) {
				rc = MS_ERR_DENIED;
			} else if ((status & MS_STATUS_FAILURE) != 0) {
				rc = MS_ERR_FAILURE;
			} else if ((status & MS_STATUS_DROPPED) != 0) {
				rc = MS_ERR_DROPPED;
			} else {
				rc = ms_win_read(&arbiter->obsrvr, base_off + MS_CH_RDATA0, &data0);
				if (rc == MS_OK && count > 4u) {
					rc = ms_win_read(&arbiter->obsrvr,
					                 base_off + MS_CH_RDATA1, &data1);
				}
				if (rc == MS_OK) {
					for (uint32_t i = 0; i < count; i++) {
						uint32_t word = i < 4u ? data0 : data1;
						bytes[i] = (uint8_t)(word >> (8u * (i % 4u)));
					}
				}
			}
		}
	}
	if (locked) {
		arbiter->unlock(arbiter->lock_ctx);
	}

	arbiter->reads++;
	arbiter->total_polls += polls;
	if (polls > arbiter->longest_polls) {
		arbiter->longest_polls = polls;
	}
	if (rc != MS_OK) {
		arbiter->failed++;
	}
	return rc;
}

const char *
ms_strerror(int rc)
{
	switch (rc) {
	case MS_OK:
		return "ok";
	case MS_ERR_PARAM:
		return "bad parameter";
	case MS_ERR_IO:
		return "arbiter window is not accessible";
	case MS_ERR_VERSION:
		return "PMIC arbiter version is older than 7";
	case MS_ERR_TIMEOUT:
		return "no answer from the arbiter";
	case MS_ERR_DENIED:
		return "the arbiter refuses";
	case MS_ERR_FAILURE:
		return "the transfer failed (nobody at that address?)";
	case MS_ERR_DROPPED:
		return "the transfer was dropped";
	case MS_ERR_CHANNEL:
		return "no matching channel in the arbiter";
	case MS_ERR_CHANNELS:
		return "the arbiter reports zero channels";
	case MS_ERR_READONLY:
		return "window is read-only";
	default:
		return "unknown SPMI error";
	}
}