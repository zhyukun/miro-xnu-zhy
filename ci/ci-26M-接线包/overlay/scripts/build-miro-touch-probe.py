#!/usr/bin/env python3
"""Build the miro touch probe archive (package/MiroTouchProbe.c plus the board layers it
calls) against this kernel's own compile record, so the flags and ABI are the kernel's and
not a host guess.

Everything is plain C with no IOKit dependency, which is why this needs no components.toml
entry: the probe is a board unit, like package/BootLog.c, and links into the kernel the
same way.
"""
import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOARD_ROOT = Path(os.environ.get('MIRO_BOARD_ROOT', ROOT))
OUT = ROOT / 'build/miro-touch'
CHECK_ONLY = '--check' in sys.argv[1:]
if not CHECK_ONLY:
    OUT.mkdir(parents=True, exist_ok=True)

RECORD_CANDIDATES = []
if os.environ.get('MIRO_STARTUP_RECORD'):
    RECORD_CANDIDATES.append(Path(os.environ['MIRO_STARTUP_RECORD']))
RECORD_CANDIDATES += [
    ROOT / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT/startup.o.json',
    Path.cwd() / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT/startup.o.json',
]
for pattern in (
    str(Path.home() / 'k80pro/unixnu/out/miro/ipados-26*/miro/tree/build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT/startup.o.json'),
    str(Path.cwd() / 'out/miro/ipados-26*/miro/tree/build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT/startup.o.json'),
    str(Path.home() / 'k80pro/unixnu/out/miro/*/miro/tree/build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT/startup.o.json'),
    str(Path.cwd() / 'out/miro/*/miro/tree/build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT/startup.o.json'),
):
    RECORD_CANDIDATES += [Path(p) for p in sorted(glob.glob(pattern))]
RECORD = next((p for p in RECORD_CANDIDATES if p.is_file()), None)
if RECORD is None:
    raise SystemExit('missing startup.o.json compile record: build the kernel once first '
                     f'(looked at {RECORD_CANDIDATES[:3]})')

record = json.loads(RECORD.read_text().strip().rstrip(','))
base = list(record['arguments'])
print(f'touch probe compile record: {RECORD}')

UNITS = [
    BOARD_ROOT / 'package/MiroTouchProbe.c',
    BOARD_ROOT / 'drivers/MiroTouch/MiroTouchClock.c',
    BOARD_ROOT / 'drivers/MiroTouch/MiroTouchSpi.c',
    BOARD_ROOT / 'drivers/QcomGeniSpi/GeniSpi.c',
]

includes = ['-I', str(BOARD_ROOT / 'drivers/MiroTouch'), '-I', str(BOARD_ROOT / 'drivers/QcomGeniSpi')]

for source in UNITS:
    if not source.is_file():
        raise SystemExit(f'missing source {source}')
if record['file'] not in base:
    raise SystemExit(f"compile record does not name its source {record['file']}")
if CHECK_ONLY:
    print(f'CHECK OK: {len(UNITS)} sources, record dir={record["directory"]}, compiler={record["arguments"][0]}')
    for source in UNITS:
        print(f'  {source}')
    raise SystemExit(0)

objects = []
for source in UNITS:
    obj = OUT / (source.stem + '.o')
    command = []
    index = 0
    while index < len(base):
        arg = base[index]
        if arg == record['file']:
            command.append(str(source))
        elif arg == '-o':
            command.extend(['-o', str(obj)])
            index += 1
        elif arg in ('-MF', '-MT', '-MJ'):
            index += 1
        elif arg == '-Xclang' and index + 1 < len(base) and base[index + 1].startswith('-W'):
            index += 1
        elif not arg.startswith('-W'):
            command.append(arg)
        index += 1
    command += includes
    result = subprocess.run(command, cwd=record['directory'], capture_output=True, text=True, timeout=180)
    if result.returncode:
        print(f'--- {source.name} failed')
        sys.stderr.write(result.stdout[-4000:] + result.stderr[-4000:])
        raise SystemExit(1)
    objects.append(obj)

archive = OUT / 'libMiroTouch.a'
if archive.exists():
    archive.unlink()
# GNU ar's long-name table is not understood by ld64; the Darwin format is.
# Prefer llvm-ar-18 where present; macOS runners can fall back to libtool -static.
def archive_command():
    for candidate in ('/usr/bin/llvm-ar-18', 'llvm-ar-18', 'llvm-ar'):
        found = candidate if Path(candidate).is_file() else shutil.which(candidate)
        if found:
            return [found, 'rcs', '--format=darwin', str(archive)] + [str(o) for o in objects]
    libtool = shutil.which('libtool') or ('/usr/bin/libtool' if Path('/usr/bin/libtool').is_file() else None)
    if libtool:
        return [libtool, '-static', '-o', str(archive)] + [str(o) for o in objects]
    return None
command = archive_command()
if command is None:
    raise SystemExit('no llvm-ar-18/llvm-ar/libtool found for Darwin archive')
result = subprocess.run(command, capture_output=True, text=True)
if result.returncode:
    sys.stderr.write(result.stdout + result.stderr)
    raise SystemExit(1)
print(f'built {archive.relative_to(ROOT)} ({archive.stat().st_size} B)')
for obj in objects:
    print(f'  {obj.name} {obj.stat().st_size} B')
