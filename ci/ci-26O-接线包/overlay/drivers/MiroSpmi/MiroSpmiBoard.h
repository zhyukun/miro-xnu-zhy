/* SPDX-License-Identifier: BSD-2-Clause-Patent
 * MiroSpmiBoard.h - board constants for the miro (Redmi K80 Pro, SM8750) SPMI PMIC arbiter.
 *
 * Every value carries its source. "DTS" is the stock device tree node qcom,spmi@c42d000
 * (miro.dts line 11665): reg-names = "cnfg", "core", "chnls", "obsrvr", "intr";
 * reg = <0xc42d000 0x4000 0xc400000 0x3000 0xc500000 0x400000 0xc440000 0x80000 0xc4c0000 0x10000>;
 * qcom,ee = <0x00>.  The register layout and channel arithmetic are the version-7 arbiter
 * layout used by Linux drivers/spmi/spmi-pmic-arb.c and by the K90 board drivers
 * (annibale_buttons.c / annibale_haptic.c).
 *
 * This header deliberately contains no PMIC peripheral addresses: callers describe the
 * peripheral they want with its ppid (slave << 8 | function) in their own board header.
 */
#ifndef MIRO_SPMI_BOARD_H
#define MIRO_SPMI_BOARD_H

/* ---- Arbiter windows (DTS reg-names order is cnfg, core, chnls, obsrvr, intr) ---- */
#define MS_ARB_CNFG_PHYS        0x0C42D000u
#define MS_ARB_CNFG_SIZE        0x00004000u
#define MS_ARB_CORE_PHYS        0x0C400000u
#define MS_ARB_CORE_SIZE        0x00003000u
#define MS_ARB_OBSRV_PHYS       0x0C440000u
#define MS_ARB_OBSRV_SIZE       0x00080000u
/* The write channel window is documented for completeness; this read-only module never maps
 * or writes it.  DTS: 0xc500000 / 0x400000. */
#define MS_ARB_CHNLS_PHYS       0x0C500000u
#define MS_ARB_CHNLS_SIZE       0x00400000u

/* DTS: qcom,ee = <0x00>. */
#define MS_ARB_EE               0u

/* ---- Core window ---- */
#define MS_ARB_VERSION          0x000u
#define MS_ARB_FEATURES         0x004u
#define MS_ARB_VERSION_7        0x70000000u
#define MS_ARB_CHANNEL_MASK     0x7FFu
#define MS_ARB_MAX_CHANNELS     0x400u /* (0x3000 core - 0x2000 map table) / 4 */

#define MS_APID_MAP(n)          (0x2000u + 4u * (n))  /* core: [19:8] = ppid */
#define MS_APID_OWNER(n)        (4u * (n))            /* cnfg: [2:0] owner system */
#define MS_APID_OWNER_MASK      7u
#define MS_APID_INTERRUPTS      (1u << 24)            /* map bit: owner also gets IRQs */

/* ---- Observer window: per-system and per-channel layout ---- */
#define MS_ARB_OBSRV_SYSTEM_STRIDE  0x8000u
#define MS_ARB_OBSRV_CHANNEL_STRIDE 0x20u

#define MS_CH_CMD               0x00u
#define MS_CH_STATUS            0x08u
#define MS_CH_RDATA0            0x18u
#define MS_CH_RDATA1            0x1Cu

#define MS_STATUS_DONE          0x1u
#define MS_STATUS_FAILURE       0x2u
#define MS_STATUS_DENIED        0x4u
#define MS_STATUS_DROPPED       0x8u

#define MS_CMD_OPC_EXT_READ     13u  /* up to four bytes */
#define MS_CMD_OPC_EXT_READL    1u   /* eight bytes */
#define MS_READ_MAX_BYTES       8u
#define MS_READ_DEFAULT_POLLS   2000u

#endif /* MIRO_SPMI_BOARD_H */