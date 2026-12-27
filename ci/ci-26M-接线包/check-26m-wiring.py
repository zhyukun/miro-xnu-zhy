#!/usr/bin/env python3
"""Offline preflight for the 26M CI wiring: real unixnu defconfig -> env expansion + hook order."""
import hashlib
import sys
from pathlib import Path

BUNDLE = Path(__file__).resolve().parent
LOCAL_BOARD = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('/home/zhyukun/k80pro/unixnu-miro')
UNIXNU_SCRIPTS = Path('/home/zhyukun/k80pro/unixnu/scripts')
sys.path.insert(0, str(UNIXNU_SCRIPTS))
from unixnu.config import parse_config
from unixnu.kernel import xnu_env


def main() -> int:
    sample = '''CONFIG_XNU_MIRO_FRAMEBUFFER=y
CONFIG_XNU_MIRO_FRAMEBUFFER_ARCHIVE="{tree}/build/miro-framebuffer/libMiroFramebuffer.a"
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

    check('XNU_MIRO_FRAMEBUFFER=1', env.get('XNU_MIRO_FRAMEBUFFER'), '1')
    check('archive path expands {tree}',
          env.get('XNU_MIRO_FRAMEBUFFER_ARCHIVE'),
          '/tmp/fake-tree/build/miro-framebuffer/libMiroFramebuffer.a')
    check('disabled probe stays 0', env.get('XNU_MIRO_TOUCH'), '0')

    script = (BUNDLE / 'build-26M.sh').read_text()
    pos_local = script.find('cat > "$ROOT/unixnu-miro/local.toml"')
    pos_hook = script.find('python3 "$APPLY_26M" --board')
    pos_build = script.find('say "6/6 构建内核')
    check('hook exists', pos_hook > 0, True)
    check('hook after local.toml', pos_local < pos_hook, True)
    check('hook before kernel build', pos_hook < pos_build, True)

    overlay = BUNDLE / 'overlay'
    for rel in ('drivers/MiroFramebuffer/MiroDrivers.h',
                'package/BootLog.c',
                'drivers/ArmDTPlatform/ArmDTPlatform.cpp',
                'scripts/build-miro-framebuffer.py'):
        check('overlay has ' + rel, (overlay / rel).is_file(), True)
    if (LOCAL_BOARD / 'drivers/MiroFramebuffer').is_dir():
        for rel in ('drivers/MiroFramebuffer/MiroDrivers.h',
                    'drivers/MiroFramebuffer/MiniIOSurface.cpp',
                    'drivers/MiroFramebuffer/MiniIOMobileFramebuffer.cpp',
                    'drivers/MiroFramebuffer/MiroFramebufferCompat.cpp',
                    'package/BootLog.c',
                    'drivers/ArmDTPlatform/ArmDTPlatform.cpp',
                    'scripts/build-miro-framebuffer.py'):
            a = hashlib.sha256((overlay / rel).read_bytes()).hexdigest()
            b = hashlib.sha256((LOCAL_BOARD / rel).read_bytes()).hexdigest()
            check('overlay matches local ' + rel, a, b)

    bad = [c for c in checks if not c[0]]
    for ok, name, got, want in checks:
        print(f'{"ok  " if ok else "FAIL"} {name}: {got} (want {want})')
    print(f'\n{len(checks) - len(bad)}/{len(checks)} passed')
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())