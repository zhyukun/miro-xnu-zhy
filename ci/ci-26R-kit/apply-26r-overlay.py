#!/usr/bin/env python3
"""Apply the 26R candidate overlay on top of the 26P-patched UniXNU-miro tree.

26R enables the persistent Data volume + swap inside the pinned Darwin virtual disk:
  * MiroUfs: miro-data-persist=3 opens the store window at the LAST `blocks` logical blocks of DWEXT1
    (never the real userdata partition); reads/writes go through darwinRead4k/darwinWrite4k with FUA.
  * RootCommands.h: hostSyncCache works without an open real-partition window (mode 3).
  * RamBlock: newer main-line transport (Kept/reset/initBlank, direct read-write, concurrent IO, write back)
    plus `mode == 3` treated as direct read-write and a blank dedicated window initialised once.
  * baseline gates: allow NATIVE_RAM_BLOCK without NATIVE_AES, and OWNER_DATA_MOUNT without BOOT_MANIFEST.
  * offline-owner-systemos-mount.patch: compile-time #error for Data mount without boot manifest becomes a comment.
"""
import argparse
import hashlib
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--board", required=True)
    ap.add_argument("--unixnu", required=True)
    args = ap.parse_args()
    board = Path(args.board).resolve()
    unixnu = Path(args.unixnu).resolve()
    if not (board / "board.toml").is_file():
        raise SystemExit(f"not a UniXNU-miro tree: {board}")
    if not (unixnu / "scripts/build-xnu-4k-baseline.sh").is_file():
        raise SystemExit(f"not a UniXNU tree: {unixnu}")

    # 1) overlay source files
    pairs = [
        (HERE / "overlay/MiroUfs/MiroUfs.cpp", board / "drivers/MiroUfs/MiroUfs.cpp"),
        (HERE / "overlay/MiroUfs/RootCommands.h", board / "drivers/MiroUfs/RootCommands.h"),
        (HERE / "overlay/RamBlock/NativeRamBlock.cpp", board / "drivers/RamBlock/NativeRamBlock.cpp"),
        (HERE / "overlay/RamBlock/PersistOverlay.h", board / "drivers/RamBlock/PersistOverlay.h"),
        (HERE / "overlay/RamBlock/SparseDisk.h", board / "drivers/RamBlock/SparseDisk.h"),
        (HERE / "overlay/RamBlock/SeedDisk.h", board / "drivers/RamBlock/SeedDisk.h"),
        (HERE / "overlay/RamBlock/DirectDisk.h", board / "drivers/RamBlock/DirectDisk.h"),
    ]
    for src, dst in pairs:
        if not src.is_file():
            raise SystemExit(f"missing overlay {src}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        print(f"26R overlay: {dst.relative_to(board)} sha256={sha256(dst)[:16]}")

    # 2) baseline script gates
    baseline = board / "scripts/build-xnu-4k-baseline.sh"
    t = baseline.read_text()
    # Relax only the two inner echo/exit pairs; upstream and miro copies wrap them in slightly different outer conditions.
    old = """    echo 'NativeRamBlock requires the qualified original storage/AES prelink closure' >&2
    exit 1
"""
    new = """    echo 'warning: 26R NativeRamBlock without NativeAES (virtual-disk Data bring-up)' >&2
"""
    if old in t:
        t = t.replace(old, new, 1)
        baseline.write_text(t)
        print("26R overlay: baseline RAM_BLOCK gate relaxed")
    elif "26R NativeRamBlock without NativeAES" not in t:
        raise SystemExit("baseline RAM_BLOCK gate anchor missing")

    t = baseline.read_text()
    old = """  echo 'Scratch Data requires authenticated original OS/owner metadata startup' >&2
  exit 1
"""
    new = """  echo 'warning: 26R Scratch Data without signed boot manifest (offline bring-up)' >&2
"""
    if old in t:
        t = t.replace(old, new, 1)
        baseline.write_text(t)
        print("26R overlay: baseline OWNER_DATA gate relaxed")
    elif "26R Scratch Data without signed boot manifest" not in t:
        raise SystemExit("baseline OWNER_DATA gate anchor missing")

    # 3) xnu patch compile-time #error guard
    patch = unixnu / "patches/xnu-12377/offline-owner-systemos-mount.patch"
    if not patch.is_file():
        raise SystemExit(f"missing {patch}")
    t = patch.read_text()
    old = "+#error Scratch Data mounting requires the authenticated original OS startup path\n"
    new = "+/* 26R bring-up: Scratch Data mount allowed without the signed boot manifest. */\n"
    if old in t:
        t = t.replace(old, new, 1)
        patch.write_text(t)
        print("26R overlay: xnu Data-mount #error guard relaxed")
    elif "26R bring-up: Scratch Data mount allowed" not in t:
        raise SystemExit("xnu patch #error anchor missing")

    # 4) self-checks
    ufs = (board / "drivers/MiroUfs/MiroUfs.cpp").read_text()
    for marker in ("gStoreRegionMode", "darwinVirtualDiskBlocks", "miro-data-persist", "value > 3"):
        if marker not in ufs:
            raise SystemExit(f"self-check missing marker {marker}")
    ram = (board / "drivers/RamBlock/NativeRamBlock.cpp").read_text()
    for marker in ("mode == 2 || mode == 3", "mode == 3)"):
        if marker not in ram:
            raise SystemExit(f"self-check missing marker {marker}")
    pop = (board / "drivers/RamBlock/PersistOverlay.h").read_text()
    if "initBlank" not in pop:
        raise SystemExit("self-check: PersistOverlay initBlank missing")
    print("26R overlay: applied and self-checked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())