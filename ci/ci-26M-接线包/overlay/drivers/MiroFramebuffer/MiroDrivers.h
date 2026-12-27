/*
 * Miro display stand-ins for the closed IOSurface / IOMobileFramebuffer kernel services.
 * Derived from the Redmi K90 (annibale) MiniDrivers.h snapshot; miro only links the
 * IOSurface and boot-framebuffer pair. Backlight, DCVS/DPU and GPU helpers are stubs
 * in MiroFramebufferCompat.cpp for the first-frame bring-up.
 */
#ifndef _IOKIT_MIRODRIVERS_H
#define _IOKIT_MIRODRIVERS_H

#include <IOKit/IOService.h>
#include <libkern/c++/OSDictionary.h>
#include <libkern/c++/OSNumber.h>

void MiniIOSurfaceStart(IOService * provider);
void MiniIOMobileFramebufferStart(IOService * provider);

/* A 32-bit number into a property dictionary (IOMobileFramebuffer's modes). */
static inline void
setNumber(OSDictionary * dict, const char * key, uint64_t value)
{
	OSNumber * n = OSNumber::withNumber(value, 32);

	if (n != NULL) {
		dict->setObject(key, n);
		n->release();
	}
}

/*
 * Between the framebuffer and the (missing on miro) backlight. The brightness
 * property handler is a stub; DCS/Dim/DpuScale code is present for source
 * parity but their constants force every hardware path off.
 */
IOReturn MiniAppleARMBacklightFramebufferProperties(OSObject * properties);
void MiniIOMobileFramebufferDim(uint32_t level);
int MiniIOMobileFramebufferDimShown(void);
bool MiniIOMobileFramebufferDCS(uint32_t value);
uint32_t MiniIOMobileFramebufferDCSWanted(void);

#endif /* _IOKIT_MIRODRIVERS_H */