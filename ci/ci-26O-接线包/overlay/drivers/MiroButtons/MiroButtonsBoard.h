/* SPDX-License-Identifier: BSD-2-Clause-Patent
 * MiroButtonsBoard.h - board constants for the miro (Redmi K80 Pro, SM8750) side buttons.
 *
 * Sources (all from the stock device tree of this phone, decompiled in
 * F:\000iOSOnRK80P\09-实机采集\20261213-0937\miro.dts.gz):
 *  - qcom,spmi@c42d000: qcom,ee = <0x00>; PMIC arbiter windows are in MiroSpmiBoard.h.
 *  - qcom,pmk8550@0 / pon_hlos@1300 (compatible qcom,pm8998-pon, PMK8550 is SPMI slave 0):
 *      pwrkey interrupts = <0x00 0x13 0x07 0x03>  -> ppid 0x013, function 0x13
 *      resin  interrupts = <0x00 0x13 0x06 0x03>  -> same ppid, bit 6 of RT_STATUS
 *  - qcom,pm8550@1 / pinctrl@8800 (compatible qcom,pm8550-gpio, SPMI slave 1):
 *      gpio_keys vol_up: gpios = <&pm8550_gpios 6 0x01> (active low), debounce 0x20 ms;
 *      key_vol_up_default: function "normal", input-enable, bias-pull-up, power-source 1.
 *      Pad 6 lives at 0x8800 + (6-1)*0x100 = 0x8d00 inside slave 1 -> ppid 0x18d.
 *
 * The button path is read-only: no PMIC register is ever written.  The only bus write is
 * the arbiter's own channel command word in MiroSpmi.  This matches the K90 annibale_buttons.c
 * safety rule and 58 §6 red line.
 */
#ifndef MIRO_BUTTONS_BOARD_H
#define MIRO_BUTTONS_BOARD_H

#include "MiroSpmiBoard.h"

/* ---- PMK8550 power-on block (SPMI slave 0, function 0x13) ---- */
#define MB_PON_PPID                 0x013u
#define MB_PON_FUNCTION             0x13u
#define MB_PON_TYPE                 0x01u
#define MB_PON_SUBTYPE_HLOS         0x09u  /* generation-3 HLOS half, K90 verified */
#define MB_PON_REG_TYPE             0x04u
#define MB_PON_REG_SUBTYPE          0x05u
#define MB_PON_REG_RT_STATUS        0x10u
#define MB_PON_REG_INT_SET_TYPE     0x11u
#define MB_PON_REG_INT_POLARITY_HIGH 0x12u
#define MB_PON_REG_INT_POLARITY_LOW 0x13u
#define MB_PON_REG_INT_ENABLED      0x15u
#define MB_PON_REG_INT_LATCHED      0x18u
#define MB_PON_REG_INT_PENDING      0x19u
#define MB_PON_KPDPWR               0x80u  /* bit 7: power / side button */
#define MB_PON_RESIN                0x40u  /* bit 6: volume down */
#define MB_PON_STATUS_COUNT         8u     /* RT_STATUS..INT_ENABLED in one read */
#define MB_PON_LATCHED_COUNT        2u     /* INT_LATCHED, INT_PENDING */

/* ---- PM8550 GPIO6 pad (SPMI slave 1, function 0x8d) ---- */
#define MB_GPIO_PPID                0x18Du
#define MB_GPIO_FUNCTION            0x8Du
#define MB_GPIO_TYPE                0x10u
#define MB_GPIO_SUBTYPE_LV          0x10u
#define MB_GPIO_SUBTYPE_MV_VIN3     0x13u
#define MB_GPIO_REG_MODE            0x40u
#define MB_GPIO_REG_SUPPLY          0x41u
#define MB_GPIO_REG_PULL            0x42u
#define MB_GPIO_REG_ENABLE          0x46u
#define MB_GPIO_REG_RT_STATUS       0x10u
#define MB_GPIO_LEVEL               0x01u  /* bit 0 of RT_STATUS: pad level */
#define MB_GPIO_CFG_COUNT           8u     /* 0x40..0x47 in one read */

/* ---- Polling and stage contract ---- */
#define MB_POLL_MS                  16u    /* 60 Hz; two equal looks confirm a change */
#define MB_DEBOUNCE_LOOKS           2u     /* kept in comments; implemented by last/down */

#define MB_STAGE_MAP                1u     /* arbiter version + channel count */
#define MB_STAGE_CHANNELS           2u     /* find PON and PM8550 GPIO6 channels */
#define MB_STAGE_IDENTIFY           3u     /* read TYPE/SUBTYPE of each peripheral */
#define MB_STAGE_INPUTS             4u     /* verify input setup, snapshot initial state */
#define MB_STAGE_WATCH              5u     /* allow mb_poll() */

/* Button record numbers match the K90 /dev/annibale-input contract (sys/annibale_input.h),
 * so the future miro injector can reuse the same record semantics. */
enum mb_key {
	MB_KEY_POWER = 0,
	MB_KEY_VOLUME_UP = 1,
	MB_KEY_VOLUME_DOWN = 2,
	MB_KEY_COUNT = 3,
};

#define MB_RECORD_POWER             1u     /* side button */
#define MB_RECORD_VOLUME_UP         2u
#define MB_RECORD_VOLUME_DOWN       3u

#endif /* MIRO_BUTTONS_BOARD_H */