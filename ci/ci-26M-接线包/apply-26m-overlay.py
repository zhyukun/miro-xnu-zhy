#!/usr/bin/env python3
"""Apply the 26M (MiroFramebuffer M1) overlay onto a prepared UniXNU-miro CI tree.

This is intentionally separate from the 26L CI script: run it *after* the kit's
unixnu-miro.diff / ArmDTPlatform / baseline retarget steps and *before* the kernel build.
It overwrites only the tested M1 files, adds the framebuffer archive builder/flag, and
inserts the XNU_MIRO_FRAMEBUFFER force_load branch into the already-retargeted baseline script.
"""
import argparse
import shutil
from pathlib import Path

OVERLAY_DIRS = [
    'drivers/MiroFramebuffer',
    'drivers/ArmDTPlatform',
    'package',
    'scripts',
]
FRAMEBUFFER_ARCHIVE_LINE = '  "build-miro-framebuffer.py",\n'
FRAMEBUFFER_FLAGS = [
    'CONFIG_XNU_MIRO_FRAMEBUFFER=y\n',
    'CONFIG_XNU_MIRO_FRAMEBUFFER_ARCHIVE="{tree}/build/miro-framebuffer/libMiroFramebuffer.a"\n',
]


def copy_overlay(board: Path, overlay: Path) -> int:
    copied = 0
    for rel in OVERLAY_DIRS:
        src = overlay / rel
        if not src.is_dir():
            raise SystemExit(f'missing overlay dir {src}')
        for item in src.rglob('*'):
            if not item.is_file():
                continue
            dst = board / item.relative_to(overlay)
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.exists() or dst.read_bytes() != item.read_bytes():
                shutil.copy2(item, dst)
                copied += 1
    return copied


def patch_board_toml(board: Path) -> bool:
    p = board / 'board.toml'
    t = p.read_text()
    if 'build-miro-framebuffer.py' in t:
        return False
    m = t.find('archives = [')
    if m < 0:
        raise SystemExit('board.toml: archives = [ not found')
    end = t.find(']', m)
    if end < 0:
        raise SystemExit('board.toml: archives list not closed')
    block = t[m:end]
    if not block.rstrip().endswith(','):
        t = t[:end].rstrip() + ',\n' + FRAMEBUFFER_ARCHIVE_LINE + t[end:]
    else:
        t = t[:end] + FRAMEBUFFER_ARCHIVE_LINE + t[end:]
    p.write_text(t)
    return True


def patch_defconfig(board: Path) -> bool:
    p = board / 'configs/miro_defconfig'
    t = p.read_text()
    if 'CONFIG_XNU_MIRO_FRAMEBUFFER=' in t:
        return False
    if not t.endswith('\n'):
        t += '\n'
    t += '\n# 26M display M1: libMiroFramebuffer.a is built by build-miro-framebuffer.py after the\n'
    t += '# bootstrap pass leaves OSIterator.cpo.json; the kernel links it only with this flag.\n'
    t += ''.join(FRAMEBUFFER_FLAGS)
    p.write_text(t)
    return True


def patch_baseline(board: Path) -> bool:
    p = board / 'scripts/build-xnu-4k-baseline.sh'
    t = p.read_text()
    if 'XNU_MIRO_FRAMEBUFFER' in t:
        return False
    anchor = '  KERNEL_EXTRA_ARCHIVES="$KERNEL_EXTRA_ARCHIVES ${XNU_EXTRA_LD_ARCHIVES:-}"'
    if anchor not in t:
        raise SystemExit('baseline script: KERNEL_EXTRA_ARCHIVES anchor not found')
    branch = '''  if [ "${XNU_MIRO_FRAMEBUFFER:-0}" = 1 ]; then
    MIRO_FRAMEBUFFER_ARCHIVE=${XNU_MIRO_FRAMEBUFFER_ARCHIVE:-$ROOT/build/miro-framebuffer/libMiroFramebuffer.a}
    test -f "$MIRO_FRAMEBUFFER_ARCHIVE"
    KERNEL_EXTRA_ARCHIVES="$KERNEL_EXTRA_ARCHIVES -Wl,-force_load,$MIRO_FRAMEBUFFER_ARCHIVE"
    KERNEL_ARCHIVE_DEPENDENCIES="$KERNEL_ARCHIVE_DEPENDENCIES $MIRO_FRAMEBUFFER_ARCHIVE"
  fi
'''
    t = t.replace(anchor, branch + anchor, 1)
    p.write_text(t)
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--board', required=True, help='path to $ROOT/unixnu-miro')
    ap.add_argument('--overlay', default=None, help='overlay dir (default: ../overlay beside this script)')
    args = ap.parse_args()
    board = Path(args.board).resolve()
    overlay = Path(args.overlay).resolve() if args.overlay else (Path(__file__).resolve().parent / 'overlay').resolve()
    if not (board / 'board.toml').is_file():
        raise SystemExit(f'not a UniXNU-miro tree: {board}')
    copied = copy_overlay(board, overlay)
    changed_toml = patch_board_toml(board)
    changed_defconfig = patch_defconfig(board)
    changed_baseline = patch_baseline(board)
    print(f'overlay={overlay}')
    print(f'copied={copied} files')
    print(f'board.toml patched={changed_toml}')
    print(f'miro_defconfig patched={changed_defconfig}')
    print(f'baseline patched={changed_baseline}')
    # Sanity: the M1 pieces must now be present.
    for rel in ('drivers/MiroFramebuffer/MiroDrivers.h',
                'drivers/MiroFramebuffer/MiniIOSurface.cpp',
                'drivers/MiroFramebuffer/MiniIOMobileFramebuffer.cpp',
                'scripts/build-miro-framebuffer.py'):
        if not (board / rel).is_file():
            raise SystemExit(f'missing after overlay: {rel}')
    print('26M overlay applied')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())