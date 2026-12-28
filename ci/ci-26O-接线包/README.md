# 26O CI overlay kit (candidate, not triggered)

This directory is the 26O candidate delta on top of `ci-26M-接线包` (current 26N kit).
It does not modify 26N/26M images, does not commit/push, and does not touch the phone.

## Files

- `patch/miro-ufs-wait-volume-exposed.patch` — the UFS wait-volume-exposed fix against 26N `MiroUfs.cpp`.
- `overlay/drivers/MiroSpmi/*`, `drivers/MiroButtons/*`, `drivers/MiroCpuFreq/MiroTsens.*` — read-only probe sources.
- `overlay/package/MiroButtonsProbe.c`, `MiroTsensProbe.c` — boot-arg gated probes (`buttons=<n>`, `tsens=<n>`).
- `overlay/package/BootLog.c` — 26N BootLog + the two weak one-shot probe hooks.
- `overlay/scripts/build-miro-buttons-probe.py`, `build-miro-tsens-probe.py` — Darwin archive builders.
- `apply-26o-overlay.py` — apply script (called by `build-26O.sh` after the 26M overlay).
- `build-26O.sh` — copy of `ci/build-26.sh` with the 3.75/6 26O hook and weak stubs added.
- `check-26o-wiring.py` — offline static/parse preflight.

## Usage on CI

Place this directory at `$KIT/ci-26O-接线包/` (next to `ci-26M-接线包/`) and run
`bash ci/build-26O.sh` with the same environment as 26N.

Default: UFS wait-volume patch only; probes excluded (link identical to 26N for peripherals).
Enable read-only probes explicitly:
- `ENABLE_MIRO_BUTTONS_PROBE=1` — adds `build-miro-buttons-probe.py`, `CONFIG_XNU_MIRO_KEYS_PROBE`,
  and force_load `libMiroButtons.a`; boot arg `buttons=1..5`.
- `ENABLE_MIRO_TSENS_PROBE=1` — adds `build-miro-tsens-probe.py`, `CONFIG_XNU_MIRO_TSENS_PROBE`,
  and force_load `libMiroTsens.a`; boot arg `tsens=1..3`.
- `ENABLE_MIRO_TOUCH_PROBE=1` — unchanged from 26N kit; boot arg `touch=1..3`.

Never use `CONFIG_XNU_MIRO_BUTTONS`/`CONFIG_XNU_MIRO_CPUFREQ` for these probes (peripheral guards forbid them in 26L).
