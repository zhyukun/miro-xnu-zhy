#!/usr/bin/env python3
"""M1 display port guard for drivers/MiroFramebuffer (57-plan A7).

Default mode is static (no build, no device):
  - all 25 source files exist (23 copied/adapted + MiroDrivers.h + Compat.cpp);
  - no active annibale_* / _kern_annibale symbol survives outside comments;
  - gFlip/gDcs/gDim/gDpuScale/gFBIdleProbe are still static constants equal to 0;
  - ArmDTPlatform.cpp calls miro_framebuffer_start only through a weak_import;
  - BootLog.c exports miro_fb_graphics_on / miro_fb_kernel_info and keeps the raw panic putc;
  - MiroFramebufferCompat.cpp provides the required shims and starts IOSurface before
    IOMobileFramebuffer;
  - scripts/build-xnu-4k-baseline.sh has the opt-in XNU_MIRO_FRAMEBUFFER force_load branch;
  - board.toml / configs/miro_defconfig / next-CI script are NOT wired yet (26L stays safe).

--build additionally runs scripts/build-miro-framebuffer.py and inspects the archive with
llvm-nm-18: the 9 OSMetaClass definitions are unique, the BootLog geometry entry points are
undefined weak imports, and the public entry points are strong definitions.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MFR = ROOT / 'drivers/MiroFramebuffer'
BOOTLOG = ROOT / 'package/BootLog.c'
ARM_DT = ROOT / 'drivers/ArmDTPlatform/ArmDTPlatform.cpp'
BASELINE = ROOT / 'scripts/build-xnu-4k-baseline.sh'
BOARD = ROOT / 'board.toml'
DEFCONFIG = ROOT / 'configs/miro_defconfig'

EXPECTED_FILES = sorted(set('''
MiniIOSurface.cpp MiniIOSurface.h MiniIOSurfaceABI.h MiniIOSurfaceABI.inc
MiniIOSurfaceStats.inc MiniIOSurfaceNotifier.inc MiniIOSurfaceProbe.inc
MiniIOSurfaceValues.inc MiniIOSurfaceUserClient.inc MiniIOSurfaceSharedEvent.inc
MiniIOMobileFramebuffer.cpp MiniFramebufferSwap.h MiniFramebufferScale.h
MiniFramebufferIsland.h MiniFramebufferFlip.inc MiniFramebufferPacing.inc
MiniFramebufferRecord.inc MiniFramebufferRows.inc MiniFramebufferYuv.inc
MiniFramebufferUserClient.inc MiniFramebufferDCS.inc MiniFramebufferDim.inc
MiniFramebufferDpuScale.inc MiroDrivers.h MiroFramebufferCompat.cpp
'''.split()))

ZERO_CONSTS = {
    'MiniFramebufferDCS.inc': 'gDcs',
    'MiniFramebufferDim.inc': 'gDim',
    'MiniFramebufferDpuScale.inc': 'gDpuScale',
    'MiniFramebufferFlip.inc': 'gFlip',
}

EXPECTED_METACLASSES = {
    'MiniIOSurface', 'IOCoreSurfaceRoot', 'IOSurfacePoolRight', 'IOSurfaceSendRight',
    'IOSurfaceRootUserClient', 'IOSurfaceSharedEventRight', 'IOAcceleratorES',
    'IOMobileFramebuffer', 'IOMobileFramebufferUserClient',
}

REQUIRED_COMPAT = [
    'miro_tl', 'miro_bl_trace', 'miro_backlight_load', 'miro_touch_display_power',
    'miro_frames_shown', 'loader_recording', 'loader_set_scanout_pa',
    'loader_set_scanout_mode', 'MiniIOSurfaceDrawn', 'MiniIOSurfaceGPUStopped',
    'MiniAppleARMBacklightFramebufferProperties', 'miro_framebuffer_start',
    'SYSCTL_NODE(_kern, OID_AUTO, miro',
]


def strip_comments(text: str) -> str:
    text = re.sub(r'/\*.*?\*/', ' ', text, flags=re.S)
    text = re.sub(r'//[^\n]*', ' ', text)
    return text


def fail(errors, message):
    errors.append(message)


def static_checks(errors):
    missing = [name for name in EXPECTED_FILES if not (MFR / name).is_file()]
    if missing:
        fail(errors, f'missing MiroFramebuffer files: {", ".join(missing)}')

    for path in sorted(MFR.glob('*')):
        if path.suffix not in ('.cpp', '.h', '.inc'):
            continue
        code = strip_comments(path.read_text())
        hit = re.search(r'\b(?:annibale_[A-Za-z0-9_]+|_kern_annibale)\b', code)
        if hit:
            fail(errors, f'{path.name}: active annibale symbol {hit.group(0)}')

    for fname, const in ZERO_CONSTS.items():
        p = MFR / fname
        if not p.is_file():
            continue
        code = strip_comments(p.read_text())
        if not re.search(r'static\s+const\s+uint32_t\s+' + const + r'\s*=\s*0\s*;', code):
            fail(errors, f'{fname}: {const} is not a static const uint32_t = 0')
        if fname == 'MiniFramebufferFlip.inc':
            for extra in ('gFBIdleProbe',):
                if not re.search(r'static\s+const\s+uint32_t\s+' + extra + r'\s*=\s*0\s*;', code):
                    fail(errors, f'{fname}: {extra} is not disabled')

    compat = strip_comments((MFR / 'MiroFramebufferCompat.cpp').read_text())
    for token in REQUIRED_COMPAT:
        if token not in compat:
            fail(errors, f'MiroFramebufferCompat.cpp missing {token}')
    start = compat.find('miro_framebuffer_start')
    if start >= 0:
        window = compat[start:]
        if window.find('MiniIOSurfaceStart(provider)') > window.find('MiniIOMobileFramebufferStart(provider)'):
            fail(errors, 'MiroFramebufferCompat.cpp starts IOMobileFramebuffer before IOSurface')
        if not (window.find('MiniIOSurfaceStart(provider)') >= 0 and window.find('MiniIOMobileFramebufferStart(provider)') >= 0):
            fail(errors, 'MiroFramebufferCompat.cpp missing start order calls')
        if '"miro-fb"' not in window:
            fail(errors, 'MiroFramebufferCompat.cpp missing miro-fb gate')

    fb = (MFR / 'MiniIOMobileFramebuffer.cpp').read_text()
    if 'miro_fb_kernel_info' not in fb or 'miro_fb_graphics_on' not in fb:
        fail(errors, 'MiniIOMobileFramebuffer.cpp missing BootLog geometry/graphics hooks')
    if not re.search(r'#define\s+kFBDefaultWidth\s+1440\b', fb) or not re.search(r'#define\s+kFBDefaultHeight\s+3200\b', fb):
        fail(errors, 'MiniIOMobileFramebuffer.cpp default geometry is not 1440x3200')
    if '"fb_threads", 1' not in fb:
        fail(errors, 'MiniIOMobileFramebuffer.cpp fb_threads default is not 1')
    if 'island mask disabled for miro' not in fb:
        fail(errors, 'MiniIOMobileFramebuffer.cpp island mask disabled log missing')

    rows = (MFR / 'MiniFramebufferRows.inc').read_text()
    body = rows[rows.find('IOMobileFramebuffer::islandMask'):]
    body = body[:body.find('\n}\n') if '\n}\n' in body else 1500]
    if 'bzero(m, sizeof(*m));' not in body:
        fail(errors, 'MiniFramebufferRows.inc islandMask does not clear the mask')

    arm = ARM_DT.read_text()
    if not re.search(r'void\s+miro_framebuffer_start\s*\([^)]*\)\s*__attribute__\(\(weak_import\)\)\s*;', arm):
        fail(errors, 'ArmDTPlatform.cpp missing weak_import miro_framebuffer_start declaration')
    if 'if (miro_framebuffer_start != nullptr)' not in arm:
        fail(errors, 'ArmDTPlatform.cpp does not null-check the weak hook')

    boot = BOOTLOG.read_text()
    for token in ('miro_fb_graphics_on', 'miro_fb_kernel_info', 'miro_fb_putc_raw', 'miro_fb_putc('):
        if token not in boot:
            fail(errors, f'package/BootLog.c missing {token}')
    if 'miro_fb_graphics = 1;' not in boot:
        fail(errors, 'package/BootLog.c graphics gate does not set miro_fb_graphics')

    base = BASELINE.read_text()
    if 'XNU_MIRO_FRAMEBUFFER' not in base or 'MIRO_FRAMEBUFFER_ARCHIVE' not in base:
        fail(errors, 'scripts/build-xnu-4k-baseline.sh missing XNU_MIRO_FRAMEBUFFER branch')

    board = BOARD.read_text()
    defconfig = DEFCONFIG.read_text()
    if 'build-miro-framebuffer.py' in board:
        fail(errors, 'board.toml already wires build-miro-framebuffer.py; wire it together with the CI patch, not by hand')
    if re.search(r'^\s*CONFIG_XNU_MIRO_FRAMEBUFFER\s*=\s*y\b', defconfig, re.M):
        fail(errors, 'configs/miro_defconfig enables CONFIG_XNU_MIRO_FRAMEBUFFER before CI/QEMU validation')

    script = ROOT / 'scripts/build-miro-framebuffer.py'
    if not script.is_file():
        fail(errors, 'missing scripts/build-miro-framebuffer.py')


def nm_tool() -> str:
    for name in ('llvm-nm-18', 'llvm-nm'):
        p = subprocess.run(['bash', '-lc', f'command -v {name}'], capture_output=True, text=True)
        if p.returncode == 0 and p.stdout.strip():
            return p.stdout.strip().splitlines()[0]
    raise SystemExit('llvm-nm-18/llvm-nm not found')


def build_checks(errors):
    result = subprocess.run([sys.executable, str(ROOT / 'scripts/build-miro-framebuffer.py')],
                            cwd=ROOT, capture_output=True, text=True, timeout=900)
    if result.returncode:
        fail(errors, 'build-miro-framebuffer.py failed: ' + (result.stdout + result.stderr)[-2000:])
        return
    archive = ROOT / 'build/miro-framebuffer/libMiroFramebuffer.a'
    if not archive.is_file():
        fail(errors, f'missing archive {archive}')
        return
    nm = nm_tool()
    defined = subprocess.run([nm, '-g', '--defined-only', str(archive)], capture_output=True, text=True, check=True).stdout
    weak = subprocess.run([nm, '-m', str(archive)], capture_output=True, text=True, check=True).stdout

    for sym in ('_miro_framebuffer_start', '_miro_tl', '_loader_recording',
                '_loader_set_scanout_pa', '_loader_set_scanout_mode',
                'MiniIOSurfaceDrawn', 'MiniIOSurfaceGPUStopped',
                'MiniAppleARMBacklightFramebufferProperties', '_sysctl__kern_miro'):
        if sym not in defined:
            fail(errors, f'archive does not define {sym}')

    for sym in ('_miro_fb_graphics_on', '_miro_fb_kernel_info'):
        if not re.search(r'\(undefined\) weak external ' + re.escape(sym) + r'\b', weak):
            fail(errors, f'{sym} is not an undefined weak import in the archive')
        if re.search(r'\s[TtSsDdBb]\s+.*' + re.escape(sym) + r'\b', defined):
            fail(errors, f'archive must not define {sym} (BootLog.c owns it)')

    classes = []
    for m in re.finditer(r'__ZN(\d+)(\w+?)10gMetaClassE', defined):
        length, name = int(m.group(1)), m.group(2)
        classes.append(name[:length])
    dup = sorted({c for c in classes if classes.count(c) > 1})
    if dup:
        fail(errors, f'duplicate OSMetaClass definitions: {", ".join(dup)}')
    if set(classes) != EXPECTED_METACLASSES:
        fail(errors, f'OSMetaClass set mismatch: got {sorted(set(classes))}')
    print(f'ok  archive {archive.stat().st_size} B, {len(classes)} OSMetaClass definitions')


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--build', action='store_true', help='also rebuild libMiroFramebuffer.a and inspect symbols')
    args = ap.parse_args()
    errors = []
    static_checks(errors)
    if errors:
        for e in errors:
            print('FAIL ' + e)
        print(f'\n{len(errors)} guard failure(s)')
        return 1
    print(f'ok  {len(EXPECTED_FILES)} MiroFramebuffer files present')
    print('ok  no active annibale_* symbols; hardware flip/DCS/Dim/DpuScale constants are 0')
    print('ok  ArmDTPlatform weak hook, BootLog geometry hook, compat shims and baseline branch present')
    print('ok  board.toml / miro_defconfig stay unwired (26L safe)')
    if args.build:
        build_checks(errors)
        if errors:
            for e in errors:
                print('FAIL ' + e)
            print(f'\n{len(errors)} build guard failure(s)')
            return 1
        print('ok  build + symbol checks passed')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())