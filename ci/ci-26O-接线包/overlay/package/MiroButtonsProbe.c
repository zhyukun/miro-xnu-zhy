// SPDX-License-Identifier: BSD-2-Clause-Patent
// MiroButtonsProbe.c - read-only on-device SPMI/button bring-up probe for miro.
//
// Runs once from BootLog's writer thread and only when the boot command line carries
// buttons=<stage> (1..5).  Every bus transfer goes through the read-only MiroSpmi arbiter
// implementation; no PMIC register is written.  Stage 5 performs one poll snapshot only:
// the probe does not start a thread and does not deliver input events.
#include <stdint.h>

#include <pexpert/pexpert.h>
#include <arm/machine_routines.h>

#include "MiroSpmi.h"
#include "MiroButtons.h"

#define MIRO_BUTTONS_WINDOW_CORE   0x3000u
#define MIRO_BUTTONS_WINDOW_CNFG   0x4000u
#define MIRO_BUTTONS_WINDOW_OBSRV  0x80000u

static void
miro_buttons_log(void *ctx, const char *line)
{
	(void) ctx;
	kprintf("MiroButtons: %s", line);
}

static uint64_t
miro_buttons_now_ms(void)
{
	uint64_t frq = 0, cnt = 0;

	__asm__ volatile ("mrs %0, cntfrq_el0" : "=r" (frq));
	__asm__ volatile ("mrs %0, cntpct_el0" : "=r" (cnt));
	if (frq == 0) {
		return 0;
	}
	return (cnt / frq) * 1000ull + ((cnt % frq) * 1000ull) / frq;
}

void
miro_buttons_probe(void)
{
	unsigned stage = 0;
	uintptr_t core_base, cnfg_base, obsrvr_base;
	struct ms_window core, cnfg, obsrvr;
	struct ms_arbiter arbiter;
	struct miro_buttons buttons;
	struct mb_hooks hooks;
	int rc;

	if (!PE_parse_boot_argn("buttons", &stage, sizeof(stage)) || stage == 0) {
		return;
	}
	if (stage > MB_STAGE_WATCH) {
		stage = MB_STAGE_WATCH;
	}

	core_base = ml_io_map((vm_offset_t) MS_ARB_CORE_PHYS, MIRO_BUTTONS_WINDOW_CORE);
	cnfg_base = ml_io_map((vm_offset_t) MS_ARB_CNFG_PHYS, MIRO_BUTTONS_WINDOW_CNFG);
	obsrvr_base = ml_io_map((vm_offset_t) MS_ARB_OBSRV_PHYS, MIRO_BUTTONS_WINDOW_OBSRV);
	kprintf("MiroButtons: stage=%u core=%p cnfg=%p obsrvr=%p\n", stage,
	        (void *) core_base, (void *) cnfg_base, (void *) obsrvr_base);
	if (core_base == 0 || cnfg_base == 0 || obsrvr_base == 0) {
		kprintf("MiroButtons: arbiter window map failed; nothing done\n");
		return;
	}

	if (ms_window_mmio(&core, (volatile void *) core_base, MIRO_BUTTONS_WINDOW_CORE) != MS_OK ||
	    ms_window_mmio(&cnfg, (volatile void *) cnfg_base, MIRO_BUTTONS_WINDOW_CNFG) != MS_OK ||
	    ms_window_mmio(&obsrvr, (volatile void *) obsrvr_base, MIRO_BUTTONS_WINDOW_OBSRV) != MS_OK) {
		kprintf("MiroButtons: window init failed; nothing done\n");
		return;
	}
	rc = ms_arbiter_attach(&arbiter, &core, &cnfg, &obsrvr, MS_ARB_EE);
	kprintf("MiroButtons: arbiter attach rc=%d (%s) version=%#x channels=%u\n",
	        rc, ms_strerror(rc), arbiter.version, arbiter.channels);
	if (rc != MS_OK) {
		return;
	}

	hooks.ctx = 0;
	hooks.log = miro_buttons_log;
	hooks.event = 0;
	rc = mb_init(&buttons, &arbiter, &hooks);
	if (rc != MB_SETUP_OK) {
		kprintf("MiroButtons: init rc=%d\n", rc);
		return;
	}
	rc = mb_setup(&buttons, stage);
	kprintf("MiroButtons: stage=%u setup=%d reached=%u reads=%llu failed=%llu\n",
	        stage, rc, buttons.stage_reached,
	        (unsigned long long) arbiter.reads, (unsigned long long) arbiter.failed);
	if (rc != MB_SETUP_OK || stage < MB_STAGE_WATCH) {
		return;
	}

	/* One snapshot only: no thread, no input event injection. */
	rc = mb_poll(&buttons, miro_buttons_now_ms());
	kprintf("MiroButtons: poll rc=%d reads=%llu failed=%llu\n", rc,
	        (unsigned long long) arbiter.reads, (unsigned long long) arbiter.failed);
	for (unsigned key = 0; key < MB_KEY_COUNT; ++key) {
		const struct mb_button *b = mb_button_state(&buttons, (enum mb_key) key);
		if (b != 0) {
			kprintf("MiroButtons: %s usable=%u live=%u last=%u down=%u presses=%u\n",
			        b->name, b->usable ? 1u : 0u, b->live ? 1u : 0u,
			        b->last ? 1u : 0u, b->down ? 1u : 0u, b->presses);
		}
	}
}