#!/usr/bin/env python3
"""Build libMiroFramebuffer.a (K90 MiniIOSurface + MiniIOMobileFramebuffer, miro glue).

Reuses this tree's own XNU C++ compile record (OSIterator.cpo.json) for the
arm64e target flags and header search paths. The record exists after one normal
kernel build: either in the board repo's build/xnu (CI) or in a local UniXNU out
tree (~/k80pro/unixnu/out/miro/.../miro/tree/build/xnu) left by the Linux build.

Usage: python3 scripts/build-miro-framebuffer.py [--record PATH] [--out DIR]
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

BOARD_CANDIDATES = [
    Path(__file__).resolve().parents[1],
    Path.cwd(),
    Path.home() / 'k80pro/unixnu-miro',
]

UNITS = [
    'MiniIOSurface.cpp',
    'MiniIOMobileFramebuffer.cpp',
    'MiroFramebufferCompat.cpp',
]


def find_board() -> Path:
    for candidate in BOARD_CANDIDATES:
        if (candidate / 'drivers/MiroFramebuffer/MiniIOSurface.cpp').is_file():
            return candidate
    raise SystemExit('cannot locate the board repo (drivers/MiroFramebuffer/MiniIOSurface.cpp)')


def record_candidates(board: Path):
    rel = 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/libkern/DEVELOPMENT/OSIterator.cpo.json'
    yield board / rel
    yield Path.cwd() / rel
    for p in sorted(glob.glob(str(Path.home() / 'k80pro/unixnu/out/miro/*/miro/tree' / rel))):
        yield Path(p)
    for p in sorted(glob.glob(str(Path.home() / 'k80pro/unixnu/out/*/*/tree' / rel))):
        yield Path(p)


def find_record(explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit).expanduser()
        if not p.is_file():
            raise SystemExit(f'missing compile record {p}')
        return p
    board = find_board()
    for p in record_candidates(board):
        if p.is_file():
            return p
    raise SystemExit('missing OSIterator.cpo.json compile record: build the kernel once first '
                     '(looked in board build/xnu and ~/k80pro/unixnu/out/miro/*/miro/tree)')


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--record')
    ap.add_argument('--out')
    args = ap.parse_args()

    board = find_board()
    record_path = find_record(args.record)
    record = json.loads(record_path.read_text().strip().rstrip(','))
    base = list(record['arguments'])
    tree = Path(__file__).resolve().parents[1]
    out = Path(args.out).expanduser() if args.out else tree / 'build/miro-framebuffer'
    out.mkdir(parents=True, exist_ok=True)

    units = [board / 'drivers/MiroFramebuffer' / name for name in UNITS]
    includes = ['-I', str(board / 'drivers/MiroFramebuffer')]

    objects = []
    for source in units:
        if not source.is_file():
            raise SystemExit(f'missing source {source}')
        obj = out / (source.name + '.o')
        command = []
        index = 0
        file_swapped = False
        while index < len(base):
            arg = base[index]
            if arg == record['file']:
                command.append(str(source))
                file_swapped = True
            elif arg == '-o':
                command.extend(['-o', str(obj)])
                index += 1
            elif arg in ('-MF', '-MT', '-MJ'):
                index += 1
            elif arg == '-Xclang' and index + 1 < len(base) and base[index + 1].startswith('-W'):
                index += 1
            elif arg.startswith('-W'):
                pass
            else:
                command.append(arg)
            index += 1
        if not file_swapped:
            command.append(str(source))
        command += includes
        print(f'compile {source.name}')
        result = subprocess.run(command, cwd=record['directory'], capture_output=True, text=True, timeout=300)
        if result.returncode:
            print(f'--- {source.name} failed')
            sys.stderr.write(result.stdout[-6000:] + result.stderr[-6000:])
            return 1
        if result.stdout.strip():
            sys.stdout.write(result.stdout[-2000:])
        objects.append(obj)

    archive = out / 'libMiroFramebuffer.a'
    if archive.exists():
        archive.unlink()
    command = None
    for candidate in ('/usr/bin/llvm-ar-18', 'llvm-ar-18', 'llvm-ar'):
        found = candidate if Path(candidate).is_file() else shutil.which(candidate)
        if found:
            command = [found, 'rcs', '--format=darwin', str(archive)] + [str(o) for o in objects]
            break
    if command is None:
        libtool = shutil.which('libtool') or ('/usr/bin/libtool' if Path('/usr/bin/libtool').is_file() else None)
        if libtool:
            command = [libtool, '-static', '-o', str(archive)] + [str(o) for o in objects]
    if command is None:
        raise SystemExit('no llvm-ar-18/llvm-ar/libtool found for Darwin archive')
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        sys.stderr.write(result.stdout + result.stderr)
        return 1
    print(f'built {archive} ({archive.stat().st_size} B)')
    for obj in objects:
        print(f'  {obj.name} {obj.stat().st_size} B')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())