#!/usr/bin/env python3
"""26AF overlay: make NativeRamBlock publish its IOMedia without IOStorageFamily personalities.

The kernel links IOStorageFamily from source, so the IOBlockStorageDriver personality
from its Info.plist is absent. MiroUfs already instantiates IOBlockStorageDriver by hand;
NativeRamBlock did not, so its IOBlockStorageDevice nub never produced a whole IOMedia and
AppleAPFSContainer never saw the seed volume. Add the manual driver attach plus media-scan
diagnostics; keep 26AE's XNU mount diagnostics and wait loop.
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
    if not (board / "board.toml").is_file():
        raise SystemExit(f"not a UniXNU-miro tree: {board}")

    src = HERE / "overlay/RamBlock/NativeRamBlock.cpp"
    dst = board / "drivers/RamBlock/NativeRamBlock.cpp"
    shutil.copyfile(src, dst)
    print(f"26AF overlay: NativeRamBlock.cpp sha256={sha256(dst)[:16]}")

    ram = dst.read_text()
    for marker in (
        "NativeRamBlock: IOBlockStorageDriver started whole=",
        "NativeRamBlock: media scan count=",
        "NativeRamBlock: seed lookup no-iterator",
        "miro-data-wait",
    ):
        if marker not in ram:
            raise SystemExit(f"26AF overlay: self-check missing marker {marker}")
    print("26AF overlay: applied and self-checked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
