/*
 * MiroFramebufferCompat.cpp: board glue for the K90 display services on miro.
 *
 * Provides everything the copied MiniIOSurface / MiniIOMobileFramebuffer sources
 * expected from annibale's drivers, without touching miro's GPU, touch, backlight
 * or MDSS hardware:
 *
 *   - miro_tl()                      trace lines into IOLog
 *   - miro_framebuffer_start()       weak hook called after ArmDTPlatform registerService()
 *   - MiniIOSurfaceDrawn/GPUStopped  CPU-only framebuffer: there is no GPU fence to wait for
 *   - loader_recording[3]            no loader screen recording on miro (zeroed)
 *   - loader_set_scanout_*           no-ops; fb_flip/fb_dcs are compiled out at runtime
 *   - kern.miro sysctl node          holds all copied framebuffer/record sysctls
 *
 * Boot args: miro-fb=1 (default) starts MiniIOSurface then MiniIOMobileFramebuffer;
 * miro-fb=0 leaves both unpublished for an A/B control boot.
 */
#include <IOKit/IOLib.h>
#include <IOKit/IOService.h>
#include <libkern/c++/OSObject.h>
#include <pexpert/pexpert.h>
#include <sys/systm.h>
#include <sys/sysctl.h>
#include <stdarg.h>
#include <stdint.h>

#include "MiroDrivers.h"
#include "MiniIOSurface.h"

extern "C" {

void
miro_tl(const char * format, ...)
{
	char line[320];
	va_list ap;
	int length;

	va_start(ap, format);
	length = vsnprintf(line, sizeof(line), format, ap);
	va_end(ap);
	if (length < 0) {
		return;
	}
	if (length >= (int) sizeof(line)) {
		line[sizeof(line) - 2] = '\n';
		line[sizeof(line) - 1] = '\0';
	}
	IOLog("%s", line);
}

/* Trace-only knob read by copied code that remains compiled but unreachable. */
uint32_t miro_bl_trace = 0;

bool
miro_backlight_load(uint32_t * panel_v_out, uint32_t * millinits_out)
{
	if (panel_v_out != NULL) {
		*panel_v_out = 0;
	}
	if (millinits_out != NULL) {
		*millinits_out = 0;
	}
	return false;
}

void
miro_touch_display_power(bool on)
{
	(void) on;
}

/* Read by the copied display code for its progress snapshot. */
uint32_t miro_frames_shown = 0;

/* The boot loader screen-recording handoff is K90-only; zeroed so rec_secs stays inert. */
uint64_t loader_recording[3] = { 0, 0, 0 };

/* Hardware flip/scanout hooks referenced by compiled-but-disabled Flip.inc paths. */
void
loader_set_scanout_pa(uint64_t pa)
{
	(void) pa;
}

void
loader_set_scanout_mode(uint64_t pa, uint32_t width, uint32_t height, uint32_t stride, uint32_t format)
{
	(void) pa;
	(void) width;
	(void) height;
	(void) stride;
	(void) format;
}

} /* extern "C" */

/*
 * Miro has no GPU driver for iOS 26 yet. Surfaces are only written by the CPU
 * (software renderer), so there is never a GPU fence to wait for and no GPU
 * fault state to report. These satisfy the symbols that AnnibaleGPU.cpp used
 * to provide on K90.
 */
bool
MiniIOSurfaceDrawn(MiniIOSurface * surface, uint64_t milliseconds)
{
	(void) surface;
	(void) milliseconds;
	return true;
}

bool
MiniIOSurfaceGPUStopped(void)
{
	return true;
}

IOReturn
MiniAppleARMBacklightFramebufferProperties(OSObject * properties)
{
	(void) properties;
	/* No backlight service exists yet; CoreBrightness can retry or degrade to software brightness. */
	return kIOReturnUnsupported;
}

/* Children of kern.miro (MiniIOMobileFramebuffer.cpp / MiniFramebufferRecord.inc). */
SYSCTL_NODE(_kern, OID_AUTO, miro, CTLFLAG_RW | CTLFLAG_LOCKED, 0, "miro display bits");

extern "C" void
miro_framebuffer_start(IOService * provider)
{
	uint32_t enabled = 1;

	if (provider == NULL) {
		return;
	}
	if (PE_parse_boot_argn("miro-fb", &enabled, sizeof(enabled)) && enabled == 0) {
		IOLog("MiroFramebuffer: miro-fb=0, IOSurface/IOMobileFramebuffer not started\n");
		return;
	}
	IOLog("MiroFramebuffer: miro-fb=%u, starting IOSurface then IOMobileFramebuffer on %s\n", enabled,
	    provider->getName());
	MiniIOSurfaceStart(provider);
	MiniIOMobileFramebufferStart(provider);
}