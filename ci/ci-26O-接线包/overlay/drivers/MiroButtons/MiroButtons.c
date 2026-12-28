/* SPDX-License-Identifier: BSD-2-Clause-Patent
 * MiroButtons.c - read-only miro button bring-up and polling (M-P04).
 */
#include "MiroButtons.h"

#include <stdarg.h>
#ifdef KERNEL
/* Avoid pulling in bsd/libkern.h here: this probe is compiled in the osfmk startup context,
 * whose libsa types conflict with the BSD export headers.  The kernel's vsnprintf symbol
 * has the standard signature (see bsd/libkern/libkern.h). */
extern int vsnprintf(char *buf, unsigned long size, const char *fmt, va_list ap);
#else
#include <stdio.h>
#endif
#include <string.h>

static void
mb_log(struct miro_buttons *buttons, const char *fmt, ...)
{
	char line[256];
	va_list ap;

	if (buttons == NULL || buttons->hooks.log == NULL) {
		return;
	}
	va_start(ap, fmt);
	vsnprintf(line, sizeof(line), fmt, ap);
	va_end(ap);
	buttons->hooks.log(buttons->hooks.ctx, line);
}

static void
mb_button_look(struct miro_buttons *buttons, enum mb_key key, bool pressed,
               uint64_t now_ms)
{
	struct mb_button *b = &buttons->key[key];
	bool steady = (pressed == b->last);
	uint64_t held_ms;

	b->last = pressed;
	if (!b->usable || !steady) {
		return;
	}
	if (!b->live) {
		if (!pressed) {
			b->live = true;
			mb_log(buttons, "buttons: %s is released now: believed from here on\n",
			       b->name);
		}
		return;
	}
	if (pressed == b->down) {
		return;
	}
	b->down = pressed;
	if (pressed) {
		b->since_ms = now_ms;
		b->presses++;
		mb_log(buttons, "buttons: %s PRESSED at %llu ms\n", b->name,
		       (unsigned long long)now_ms);
	} else {
		held_ms = now_ms >= b->since_ms ? now_ms - b->since_ms : 0;
		mb_log(buttons, "buttons: %s released at %llu ms, after %llu ms\n",
		       b->name, (unsigned long long)now_ms, (unsigned long long)held_ms);
	}
	if (buttons->hooks.event != NULL) {
		buttons->hooks.event(buttons->hooks.ctx, key, b->record, pressed, now_ms);
	}
}

static bool
mb_identify(struct miro_buttons *buttons, const struct ms_channel *ch,
            const char *name, uint8_t type, uint8_t subtype_lo, uint8_t subtype_hi)
{
	uint8_t is[2] = { 0, 0 };
	int rc;

	if (!ch->found) {
		return false;
	}
	mb_log(buttons,
	       "buttons: next: read the type of %s through channel %u (2 registers of ppid %#x)\n",
	       name, ch->channel, ch->ppid);
	rc = ms_read(buttons->spmi, ch, MB_PON_REG_TYPE, is, sizeof(is), 0);
	if (rc != MS_OK) {
		mb_log(buttons, "buttons: %s: %s\n", name, ms_strerror(rc));
		return false;
	}
	mb_log(buttons, "buttons: %s says type %#x, subtype %#x\n", name, is[0], is[1]);
	if (is[0] != type || is[1] < subtype_lo || is[1] > subtype_hi) {
		mb_log(buttons,
		       "buttons: ... which is not what this driver knows (type %#x, subtype %#x to %#x): left alone\n",
		       type, subtype_lo, subtype_hi);
		return false;
	}
	return true;
}

static int
mb_stage_inputs(struct miro_buttons *buttons)
{
	uint8_t pon_status[MB_PON_STATUS_COUNT] = { 0 };
	uint8_t pon_more[MB_PON_LATCHED_COUNT] = { 0 };
	uint8_t gpio_cfg[MB_GPIO_CFG_COUNT] = { 0 };
	uint8_t gpio_status = 0;
	int rc;

	for (uint32_t i = 0; i < MB_KEY_COUNT; i++) {
		buttons->key[i].usable = false;
		buttons->key[i].live = false;
		buttons->key[i].last = false;
		buttons->key[i].down = false;
		buttons->key[i].since_ms = 0;
	}

	if (buttons->pon_known) {
		mb_log(buttons,
		       "buttons: next: read the status and the interrupt setup of the PMK8550 PON (registers 0x1310 to 0x1319)\n");
		rc = ms_read(buttons->spmi, &buttons->pon_ch, MB_PON_REG_RT_STATUS,
		             pon_status, sizeof(pon_status), 0);
		if (rc == MS_OK) {
			rc = ms_read(buttons->spmi, &buttons->pon_ch, MB_PON_REG_INT_LATCHED,
			             pon_more, sizeof(pon_more), 0);
		}
		if (rc != MS_OK) {
			mb_log(buttons, "buttons: the PMK8550's power-on block: %s\n",
			       ms_strerror(rc));
		} else {
			mb_log(buttons,
			       "buttons: power-on block: status %#x (power %s, volume down %s); interrupts: edge %#x, high %#x, low %#x, enabled %#x, latched %#x, pending %#x\n",
			       pon_status[0],
			       (pon_status[0] & MB_PON_KPDPWR) ? "HELD" : "released",
			       (pon_status[0] & MB_PON_RESIN) ? "HELD" : "released",
			       pon_status[MB_PON_REG_INT_SET_TYPE - MB_PON_REG_RT_STATUS],
			       pon_status[MB_PON_REG_INT_POLARITY_HIGH - MB_PON_REG_RT_STATUS],
			       pon_status[MB_PON_REG_INT_POLARITY_LOW - MB_PON_REG_RT_STATUS],
			       pon_status[MB_PON_REG_INT_ENABLED - MB_PON_REG_RT_STATUS],
			       pon_more[0], pon_more[1]);
			buttons->key[MB_KEY_POWER].usable = true;
			buttons->key[MB_KEY_VOLUME_DOWN].usable = true;
			buttons->key[MB_KEY_POWER].last =
			    (pon_status[0] & MB_PON_KPDPWR) != 0;
			buttons->key[MB_KEY_VOLUME_DOWN].last =
			    (pon_status[0] & MB_PON_RESIN) != 0;
		}
	}

	if (buttons->gpio_known) {
		uint32_t mode, pull;
		bool enabled;

		mb_log(buttons,
		       "buttons: next: read the setup and the level of PM8550 GPIO6 (registers 0x8d40 to 0x8d47, 0x8d10)\n");
		rc = ms_read(buttons->spmi, &buttons->volup_ch, MB_GPIO_REG_MODE,
		             gpio_cfg, sizeof(gpio_cfg), 0);
		if (rc == MS_OK) {
			rc = ms_read(buttons->spmi, &buttons->volup_ch, MB_GPIO_REG_RT_STATUS,
			             &gpio_status, 1, 0);
		}
		if (rc != MS_OK) {
			mb_log(buttons, "buttons: PM8550 GPIO6: %s\n", ms_strerror(rc));
		} else {
			mode = gpio_cfg[0] & 3u;
			pull = gpio_cfg[MB_GPIO_REG_PULL - MB_GPIO_REG_MODE] & 7u;
			enabled = (gpio_cfg[MB_GPIO_REG_ENABLE - MB_GPIO_REG_MODE] & 0x80u) != 0;
			mb_log(buttons,
			       "buttons: volume up's pin: mode %u (%s), supply %u, pull %u (%s), %s; registers 0x40.. = %02x %02x %02x %02x %02x %02x %02x %02x; level %s\n",
			       mode,
			       mode == 0 ? "input" : mode == 1 ? "output" :
			       mode == 2 ? "input and output" : "analog",
			       gpio_cfg[MB_GPIO_REG_SUPPLY - MB_GPIO_REG_MODE] & 7u,
			       pull, pull < 4 ? "up" : pull == 4 ? "down" : "none",
			       enabled ? "enabled" : "DISABLED",
			       gpio_cfg[0], gpio_cfg[1], gpio_cfg[2], gpio_cfg[3],
			       gpio_cfg[4], gpio_cfg[5], gpio_cfg[6], gpio_cfg[7],
			       (gpio_status & MB_GPIO_LEVEL) ? "high (released)" : "LOW (held)");
			if (mode != 0 || pull >= 4 || !enabled) {
				mb_log(buttons,
				       "buttons: volume up's pin is not an enabled input with a pull-up. Making it one is a write to the PMIC, which this driver does not do: volume up is left alone\n");
			} else {
				buttons->key[MB_KEY_VOLUME_UP].usable = true;
				buttons->key[MB_KEY_VOLUME_UP].last =
				    (gpio_status & MB_GPIO_LEVEL) == 0;
			}
		}
	}

	if (!buttons->key[MB_KEY_POWER].usable &&
	    !buttons->key[MB_KEY_VOLUME_DOWN].usable &&
	    !buttons->key[MB_KEY_VOLUME_UP].usable) {
		mb_log(buttons, "buttons: nothing that can be read: no buttons\n");
		return MB_SETUP_ERR_NO_KEYS;
	}
	if (buttons->key[MB_KEY_POWER].last ||
	    buttons->key[MB_KEY_VOLUME_DOWN].last ||
	    buttons->key[MB_KEY_VOLUME_UP].last) {
		mb_log(buttons,
		       "buttons: a key reads as held before anything was watched:%s%s%s. It is not reported until it has been seen released\n",
		       buttons->key[MB_KEY_POWER].last ? " power" : "",
		       buttons->key[MB_KEY_VOLUME_UP].last ? " volume-up" : "",
		       buttons->key[MB_KEY_VOLUME_DOWN].last ? " volume-down" : "");
	}
	for (uint32_t i = 0; i < MB_KEY_COUNT; i++) {
		buttons->key[i].live = buttons->key[i].usable && !buttons->key[i].last;
	}
	return MB_SETUP_OK;
}

int
mb_init(struct miro_buttons *buttons, struct ms_arbiter *spmi,
        const struct mb_hooks *hooks)
{
	if (buttons == NULL || spmi == NULL) {
		return MB_SETUP_ERR_PARAM;
	}
	memset(buttons, 0, sizeof(*buttons));
	buttons->spmi = spmi;
	if (hooks != NULL) {
		buttons->hooks = *hooks;
	}
	buttons->key[MB_KEY_POWER].name = "power";
	buttons->key[MB_KEY_POWER].record = (uint8_t)MB_RECORD_POWER;
	buttons->key[MB_KEY_VOLUME_UP].name = "volume up";
	buttons->key[MB_KEY_VOLUME_UP].record = (uint8_t)MB_RECORD_VOLUME_UP;
	buttons->key[MB_KEY_VOLUME_DOWN].name = "volume down";
	buttons->key[MB_KEY_VOLUME_DOWN].record = (uint8_t)MB_RECORD_VOLUME_DOWN;
	return MB_SETUP_OK;
}

int
mb_setup(struct miro_buttons *buttons, uint32_t max_stage)
{
	int rc;

	if (buttons == NULL || buttons->spmi == NULL || max_stage == 0) {
		return MB_SETUP_ERR_PARAM;
	}
	if (max_stage > MB_STAGE_WATCH) {
		max_stage = MB_STAGE_WATCH;
	}
	if (buttons->stage_reached >= max_stage) {
		return MB_SETUP_OK;
	}

	for (uint32_t stage = buttons->stage_reached + 1; stage <= max_stage; stage++) {
		switch (stage) {
		case MB_STAGE_MAP:
			if (!buttons->spmi->ready) {
				mb_log(buttons, "buttons: the PMIC arbiter is not ready: no buttons\n");
				return MB_SETUP_ERR_ARBITER;
			}
			mb_log(buttons, "buttons: PMIC arbiter version %#x, %u channels\n",
			       buttons->spmi->version, buttons->spmi->channels);
			break;
		case MB_STAGE_CHANNELS:
			mb_log(buttons,
			       "buttons: step 2: look through the arbiter's table for the channels of the two peripherals\n");
			memset(&buttons->pon_ch, 0, sizeof(buttons->pon_ch));
			memset(&buttons->volup_ch, 0, sizeof(buttons->volup_ch));
			rc = ms_find_channel(buttons->spmi, MB_PON_PPID, MB_PON_FUNCTION,
			                     &buttons->pon_ch);
			if (rc == MS_ERR_CHANNEL) {
				mb_log(buttons,
				       "buttons: no channel of the arbiter is the PMK8550's power-on block (slave %u, function %#x)\n",
				       MB_PON_PPID >> 8, MB_PON_FUNCTION);
			} else if (rc != MS_OK) {
				mb_log(buttons, "buttons: finding the power-on block: %s\n",
				       ms_strerror(rc));
				return rc;
			} else {
				mb_log(buttons,
				       "buttons: channel %u is %#x (the PMK8550's power-on block%s); owner system %u\n",
				       buttons->pon_ch.channel, buttons->pon_ch.ppid,
				       buttons->pon_ch.exact ? "" : ", not the exact ppid", buttons->pon_ch.owner);
			}
			rc = ms_find_channel(buttons->spmi, MB_GPIO_PPID, MB_GPIO_FUNCTION,
			                     &buttons->volup_ch);
			if (rc == MS_ERR_CHANNEL) {
				mb_log(buttons,
				       "buttons: no channel of the arbiter is PM8550 GPIO6 (slave %u, function %#x)\n",
				       MB_GPIO_PPID >> 8, MB_GPIO_FUNCTION);
			} else if (rc != MS_OK) {
				mb_log(buttons, "buttons: finding PM8550 GPIO6: %s\n",
				       ms_strerror(rc));
				return rc;
			} else {
				mb_log(buttons,
				       "buttons: channel %u is %#x (PM8550 GPIO6%s); owner system %u\n",
				       buttons->volup_ch.channel, buttons->volup_ch.ppid,
				       buttons->volup_ch.exact ? "" : ", not the exact ppid", buttons->volup_ch.owner);
			}
			break;
		case MB_STAGE_IDENTIFY:
			buttons->pon_known = mb_identify(buttons, &buttons->pon_ch,
			                                 "the PMK8550's power-on block",
			                                 MB_PON_TYPE, MB_PON_SUBTYPE_HLOS,
			                                 MB_PON_SUBTYPE_HLOS);
			buttons->gpio_known = mb_identify(buttons, &buttons->volup_ch,
			                                  "GPIO6 of the PM8550",
			                                  MB_GPIO_TYPE, MB_GPIO_SUBTYPE_LV,
			                                  MB_GPIO_SUBTYPE_MV_VIN3);
			break;
		case MB_STAGE_INPUTS:
			rc = mb_stage_inputs(buttons);
			if (rc != MB_SETUP_OK) {
				return rc;
			}
			break;
		case MB_STAGE_WATCH:
			buttons->watch_enabled = true;
			mb_log(buttons,
			       "buttons: step 5: watching%s%s%s, every %u ms: power is the side button\n",
			       buttons->key[MB_KEY_POWER].usable ? " power" : "",
			       buttons->key[MB_KEY_VOLUME_UP].usable ? " volume-up" : "",
			       buttons->key[MB_KEY_VOLUME_DOWN].usable ? " volume-down" : "",
			       MB_POLL_MS);
			break;
		default:
			return MB_SETUP_ERR_PARAM;
		}
		buttons->stage_reached = stage;
	}
	return MB_SETUP_OK;
}

int
mb_poll(struct miro_buttons *buttons, uint64_t now_ms)
{
	int first_error = MS_OK;
	int rc;
	uint8_t status = 0;

	if (buttons == NULL || buttons->spmi == NULL || !buttons->watch_enabled) {
		return MS_ERR_PARAM;
	}

	if (buttons->key[MB_KEY_POWER].usable ||
	    buttons->key[MB_KEY_VOLUME_DOWN].usable) {
		rc = ms_read(buttons->spmi, &buttons->pon_ch, MB_PON_REG_RT_STATUS,
		             &status, 1, 0);
		if (rc == MS_OK) {
			buttons->poll_reads++;
			mb_button_look(buttons, MB_KEY_POWER,
			               (status & MB_PON_KPDPWR) != 0, now_ms);
			mb_button_look(buttons, MB_KEY_VOLUME_DOWN,
			               (status & MB_PON_RESIN) != 0, now_ms);
		} else {
			buttons->poll_errors++;
			if (buttons->error_logs < 8) {
				buttons->error_logs++;
				mb_log(buttons, "buttons: reading the PMK8550's power-on block: %s\n",
				       ms_strerror(rc));
			}
			if (first_error == MS_OK) {
				first_error = rc;
			}
		}
	}

	if (buttons->key[MB_KEY_VOLUME_UP].usable) {
		rc = ms_read(buttons->spmi, &buttons->volup_ch, MB_GPIO_REG_RT_STATUS,
		             &status, 1, 0);
		if (rc == MS_OK) {
			buttons->poll_reads++;
			/* The key pulls the pad low: pressed = level is low. */
			mb_button_look(buttons, MB_KEY_VOLUME_UP,
			               (status & MB_GPIO_LEVEL) == 0, now_ms);
		} else {
			buttons->poll_errors++;
			if (buttons->error_logs < 8) {
				buttons->error_logs++;
				mb_log(buttons, "buttons: reading PM8550 GPIO6: %s\n",
				       ms_strerror(rc));
			}
			if (first_error == MS_OK) {
				first_error = rc;
			}
		}
	}
	return first_error;
}

const struct mb_button *
mb_button_state(const struct miro_buttons *buttons, enum mb_key key)
{
	if (buttons == NULL || key >= MB_KEY_COUNT) {
		return NULL;
	}
	return &buttons->key[key];
}