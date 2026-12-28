#!/usr/bin/env python3
"""Offline preflight for the 26O CI overlay kit (no CI trigger, no device access)."""
import hashlib
import sys
from pathlib import Path

BUNDLE = Path(__file__).resolve().parent
LOCAL_BOARD = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('/home/zhyukun/k80pro/unixnu-miro')
UNIXNU_SCRIPTS = Path('/home/zhyukun/k80pro/unixnu/scripts')
sys.path.insert(0, str(UNIXNU_SCRIPTS))
from unixnu.config import parse_config
from unixnu.kernel import xnu_env


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    sample = '''CONFIG_XNU_MIRO_FRAMEBUFFER=y
CONFIG_XNU_MIRO_FRAMEBUFFER_ARCHIVE="{tree}/build/miro-framebuffer/libMiroFramebuffer.a"
CONFIG_XNU_MIRO_KEYS_PROBE=y
CONFIG_XNU_MIRO_KEYS_PROBE_ARCHIVE="{tree}/build/miro-buttons/libMiroButtons.a"
CONFIG_XNU_MIRO_TSENS_PROBE=y
CONFIG_XNU_MIRO_TSENS_PROBE_ARCHIVE="{tree}/build/miro-tsens/libMiroTsens.a"
CONFIG_XNU_MIRO_TOUCH=n
'''
    cfg = parse_config(sample)

    class Ctx:
        tree = Path('/tmp/fake-tree')

        def need_config(self):
            return cfg

    env = xnu_env(Ctx())
    checks = []

    def check(name, got, want):
        checks.append((got == want, name, got, want))

    check('XNU_MIRO_KEYS_PROBE=1', env.get('XNU_MIRO_KEYS_PROBE'), '1')
    check('keys archive path expands {tree}', env.get('XNU_MIRO_KEYS_PROBE_ARCHIVE'),
          '/tmp/fake-tree/build/miro-buttons/libMiroButtons.a')
    check('XNU_MIRO_TSENS_PROBE=1', env.get('XNU_MIRO_TSENS_PROBE'), '1')
    check('tsens archive path expands {tree}', env.get('XNU_MIRO_TSENS_PROBE_ARCHIVE'),
          '/tmp/fake-tree/build/miro-tsens/libMiroTsens.a')
    check('framebuffer archive still expands', env.get('XNU_MIRO_FRAMEBUFFER_ARCHIVE'),
          '/tmp/fake-tree/build/miro-framebuffer/libMiroFramebuffer.a')
    check('disabled touch stays 0', env.get('XNU_MIRO_TOUCH'), '0')

    script = (BUNDLE / 'build-26O.sh').read_text()
    pos_local = script.find('cat > "$ROOT/unixnu-miro/local.toml"')
    pos_26m = script.find('python3 "$APPLY_26M" --board')
    pos_26o = script.find('python3 "$APPLY_26O" --board')
    pos_build = script.find('say "6/6 构建内核')
    check('26O hook exists', pos_26o > 0, True)
    check('26O hook after local.toml', pos_local < pos_26o, True)
    check('26O hook after 26M overlay', pos_26m > 0 and pos_26m < pos_26o, True)
    check('26O hook before kernel build', 0 < pos_26o < pos_build, True)
    check('build script has buttons-probe switch', 'ENABLE_MIRO_BUTTONS_PROBE' in script, True)
    check('build script has tsens-probe switch', 'ENABLE_MIRO_TSENS_PROBE' in script, True)
    for sym in ('miro_buttons_probe', 'miro_tsens_probe', 'miro_touch_probe', 'miro_display_probe'):
        check('weak stub ' + sym, f'void {sym}(void)' in script, True)

    bootlog = (BUNDLE / 'overlay/package/BootLog.c').read_text()
    for hook in ('miro_buttons_probe', 'miro_tsens_probe', 'miro_touch_probe', 'miro_display_probe'):
        check('BootLog hook ' + hook, hook in bootlog, True)

    patch = (BUNDLE / 'patch/miro-ufs-wait-volume-exposed.patch').read_text()
    for marker in ('bool volumeExposed () const { return volumeRegistered; }',
                   'ready = exposed && mediaWithUuidExists (uuid, device);',
                   'ready = exposed && mediaUnderWindow (device);',
                   'for (unsigned tick = 0; tick <= gateTicks; ++tick)'):
        check('UFS patch marker ' + marker[:35], marker in patch, True)

    overlay = BUNDLE / 'overlay'
    expected = [
        'drivers/MiroSpmi/MiroSpmi.c', 'drivers/MiroSpmi/MiroSpmi.h',
        'drivers/MiroSpmi/MiroSpmiBoard.h', 'drivers/MiroButtons/MiroButtons.c',
        'drivers/MiroButtons/MiroButtons.h', 'drivers/MiroButtons/MiroButtonsBoard.h',
        'drivers/MiroCpuFreq/MiroTsens.c', 'drivers/MiroCpuFreq/MiroTsens.h',
        'package/MiroButtonsProbe.c', 'package/MiroTsensProbe.c',
        'scripts/build-miro-buttons-probe.py', 'scripts/build-miro-tsens-probe.py',
        'package/BootLog.c',
    ]
    for rel in expected:
        check('overlay has ' + rel, (overlay / rel).is_file(), True)
    if (LOCAL_BOARD / 'drivers/MiroSpmi').is_dir():
        for rel in expected:
            src = overlay / rel
            dst = LOCAL_BOARD / rel
            if src.is_file() and dst.is_file():
                if rel == 'package/BootLog.c':
                    # bundle BootLog is 26N overlay + probe hooks; it intentionally differs from local.
                    continue
                check('overlay matches local ' + rel, sha256(src), sha256(dst))

    bad = [c for c in checks if not c[0]]
    for ok, name, got, want in checks:
        print(f'{"ok  " if ok else "FAIL"} {name}: {got} (want {want})')
    print(f'\n{len(checks) - len(bad)}/{len(checks)} passed')
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())