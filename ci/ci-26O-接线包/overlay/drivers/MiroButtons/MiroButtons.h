/* SPDX-License-Identifier: BSD-2-Clause-Patent
 * MiroButtons.h - read-only miro side-button (power / volume up / volume down) state machine.
 *
 * This is the host-testable core of M-P04.  It has no XNU dependency: the caller supplies
 * a ready MiroSpmi arbiter plus optional log/event hooks.  mb_setup() executes the same
 * five bring-up stages as the K90 driver (buttons_hv_steps=1..5), and mb_poll() is called
 * every MB_POLL_MS while stage 5 is active.
 *
 * No PMIC write path exists in this module; every transfer goes through ms_read().
 */
#ifndef MIRO_BUTTONS_H
#define MIRO_BUTTONS_H

#include <stdbool.h>
#include <stdint.h>
#include "MiroButtonsBoard.h"
#include "MiroSpmi.h"

enum mb_setup_result {
	MB_SETUP_OK = 0,
	MB_SETUP_ERR_PARAM = -100,
	MB_SETUP_ERR_ARBITER = -101,
	MB_SETUP_ERR_NO_KEYS = -102,
};

struct mb_hooks {
	void *ctx;
	void (*log)(void *ctx, const char *line);
	void (*event)(void *ctx, enum mb_key key, uint8_t record, bool pressed, uint64_t now_ms);
};

struct mb_button {
	const char *name;
	uint8_t record;
	bool usable;      /* its input is verified as the expected kind */
	bool live;        /* has been seen released; keys held at boot stay muted until then */
	bool last;        /* raw sample from the previous look */
	bool down;        /* debounced state reported to user space */
	uint64_t since_ms;
	uint32_t presses;
};

struct miro_buttons {
	struct ms_arbiter *spmi;
	struct mb_hooks hooks;

	struct mb_button key[MB_KEY_COUNT];
	struct ms_channel pon_ch;
	struct ms_channel volup_ch;
	bool pon_known;
	bool gpio_known;

	uint32_t stage_reached;
	bool watch_enabled;

	uint32_t poll_reads;
	uint32_t poll_errors;
	uint32_t error_logs;
};

/* Initialize state for one button controller.  Does not touch hardware. */
int mb_init(struct miro_buttons *buttons, struct ms_arbiter *spmi,
            const struct mb_hooks *hooks);

/* Advance bring-up through `max_stage` (1..5, matching buttons_hv_steps).  Re-entrant:
 * calling again with a larger stage continues from stage_reached.  Stage 5 only enables
 * mb_poll(); it does not start a thread.  Returns MB_SETUP_OK, MB_SETUP_ERR_*, or a
 * negative SPMI error if an arbiter table read failed. */
int mb_setup(struct miro_buttons *buttons, uint32_t max_stage);

/* One 60 Hz look at both peripherals.  Caller must have completed stage 5.  Returns
 * MS_OK, or the first SPMI read error; a failed group is skipped while the other group
 * is still polled. */
int mb_poll(struct miro_buttons *buttons, uint64_t now_ms);

/* Read-only accessor for tests and for the future /dev contract. */
const struct mb_button *mb_button_state(const struct miro_buttons *buttons, enum mb_key key);

#endif /* MIRO_BUTTONS_H */