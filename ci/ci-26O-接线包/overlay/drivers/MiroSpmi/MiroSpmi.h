/* SPDX-License-Identifier: BSD-2-Clause-Patent
 * MiroSpmi.h - read-only SPMI PMIC arbiter (version 7) for miro.
 *
 * The module owns only the shared bus mechanics: channel discovery and reads through the
 * v7 observer window.  There is intentionally no peripheral-write API.  The single write
 * the hardware requires is the command word in the arbiter's own observer channel; PMIC
 * registers are never written by this module (red line from 58 §6: PMIC writes default off).
 *
 * No IOKit or XNU dependency: callers supply register windows (plain MMIO or rd/wr
 * callbacks) and optional lock hooks, so the host test drives the same code against a fake
 * arbiter register file.  Kernel callers must share one lock across all peripherals that
 * use the arbiter (buttons, haptics, battery), because two concurrent transfers on the
 * same system's channels make the arbiter drop one.
 */
#ifndef MIRO_SPMI_H
#define MIRO_SPMI_H

#include <stdbool.h>
#include <stdint.h>
#include "MiroSpmiBoard.h"

enum ms_result {
	MS_OK = 0,
	MS_ERR_PARAM = -1,
	MS_ERR_IO = -2,
	MS_ERR_VERSION = -3,
	MS_ERR_TIMEOUT = -4,
	MS_ERR_DENIED = -5,
	MS_ERR_FAILURE = -6,
	MS_ERR_DROPPED = -7,
	MS_ERR_CHANNEL = -8,
	MS_ERR_CHANNELS = -9,
	MS_ERR_READONLY = -10,
};

struct ms_window {
	volatile uint32_t *base;   /* plain MMIO base, used when rd is NULL */
	uint32_t size;             /* window size in bytes */
	void *ctx;                 /* passed to rd/wr callbacks */
	uint32_t (*rd)(void *ctx, uint32_t off);
	int (*wr)(void *ctx, uint32_t off, uint32_t value); /* NULL = read-only window */
};

/* Initialize a plain-MMIO window (no callbacks).  Returns MS_OK or MS_ERR_PARAM. */
int ms_window_mmio(struct ms_window *w, volatile void *base, uint32_t size);

/* Initialize a callback-backed window.  wr may be NULL for a read-only window. */
int ms_window_ops(struct ms_window *w, void *ctx, uint32_t size,
                  uint32_t (*rd)(void *ctx, uint32_t off),
                  int (*wr)(void *ctx, uint32_t off, uint32_t value));

struct ms_channel {
	uint16_t channel;
	uint16_t ppid;       /* the ppid in the arbiter table: slave << 8 | function */
	uint8_t function;    /* the function byte requested (for diagnostics) */
	uint8_t owner;       /* system allowed to write through this channel */
	bool found;
	bool exact;          /* table ppid equals the full requested ppid */
};

struct ms_arbiter {
	struct ms_window core;
	struct ms_window cnfg;
	struct ms_window obsrvr;
	uint32_t system;      /* qcom,ee */
	uint32_t version;
	uint32_t channels;    /* usable channel count, <= MS_ARB_MAX_CHANNELS */
	bool ready;

	/* Optional serialization of whole read transfers.  Both NULL or both set. */
	void *lock_ctx;
	void (*lock)(void *ctx);
	void (*unlock)(void *ctx);

	/* Read transfer statistics (for bring-up logs and tests). */
	uint64_t reads;
	uint64_t failed;
	uint64_t total_polls;
	uint32_t longest_polls;
};

/* Validate the three windows, read version and channel count, and require version >= 7.
 * Does not map MMIO; the caller maps the windows first.  Returns:
 *   MS_OK, MS_ERR_PARAM, MS_ERR_VERSION, MS_ERR_CHANNELS, MS_ERR_IO. */
int ms_arbiter_attach(struct ms_arbiter *arbiter,
                      const struct ms_window *core,
                      const struct ms_window *cnfg,
                      const struct ms_window *obsrvr,
                      uint32_t system);

/* Optional lock hooks (both must be supplied together or both NULL). */
int ms_arbiter_set_lock(struct ms_arbiter *arbiter, void *ctx,
                        void (*lock)(void *ctx), void (*unlock)(void *ctx));

/* Find the arbiter channel for a ppid (slave << 8 | function).  Chooses the exact ppid if
 * one exists; otherwise accepts a table entry whose function byte matches, preferring one
 * owned by our system.  The caller must still ask the peripheral what it is (identify)
 * before trusting a non-exact candidate.  Returns MS_OK when found, MS_ERR_CHANNEL if not,
 * or an I/O error while reading the tables. */
int ms_find_channel(struct ms_arbiter *arbiter, uint16_t ppid, uint8_t function,
                    struct ms_channel *out);

/* Read 1..8 registers starting at `reg` from the peripheral behind `channel`.  `max_polls`
 * is the number of status reads allowed before giving up; 0 means MS_READ_DEFAULT_POLLS.
 * The only bus write is the arbiter's channel command word.  Returns MS_OK, an SPMI error
 * (-4..-7) or a parameter/I/O error. */
int ms_read(struct ms_arbiter *arbiter, const struct ms_channel *channel,
            uint8_t reg, uint8_t *bytes, uint32_t count, uint32_t max_polls);

/* Human-readable result, never NULL. */
const char *ms_strerror(int rc);

#endif /* MIRO_SPMI_H */