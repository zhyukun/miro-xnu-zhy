#!/usr/bin/env python3
"""Apply the 26P candidate overlay on top of the 26O-patched UniXNU-miro tree.

26P fixes the SystemOS BSD device node:
  * attach IOMediaBSDClient only after /dev is mounted (/dev/null resolves);
  * verify the resulting /dev/<bsdName> node exists and its dev_t matches Major/Minor;
  * stop leaking failed/old clients and clear stale BSD properties on failure;
  * retry/expose pending windows from native_verified_block_volume_device() for up to 10 s;
  * refuse cacheMediaCandidate when the /dev node is absent (no major/minor fallback).
"""
import argparse
import hashlib
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
UFS_26O_SHA = "ab972d47d44302b27111cb2c047b49295ec9779a7b0f2d0b8662ac22ceb43905"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--board", required=True)
    args = ap.parse_args()
    board = Path(args.board).resolve()
    if not (board / "board.toml").is_file():
        raise SystemExit(f"not a UniXNU-miro tree: {board}")
    ufs = board / "drivers/MiroUfs/MiroUfs.cpp"
    if not ufs.is_file():
        raise SystemExit(f"missing {ufs}")
    text = ufs.read_text(errors="replace")
    if "exposeVolumeLocked ()" in text:
        print("26P overlay: ufs_patch=already-applied")
        return 0
    got = sha256(ufs)
    if got != UFS_26O_SHA:
        raise SystemExit(f"MiroUfs.cpp sha256 {got[:16]} != 26O-patched {UFS_26O_SHA[:16]}; refusing to patch")
    patch = HERE / "patch/miro-ufs-defer-devfs-node.patch"
    if not patch.is_file():
        raise SystemExit(f"missing {patch}")
    r = subprocess.run(["git", "-C", str(board), "apply", "--check", str(patch)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("git apply --check failed:\n" + r.stdout + r.stderr)
    r = subprocess.run(["git", "-C", str(board), "apply", str(patch)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("git apply failed:\n" + r.stdout + r.stderr)
    print("26P overlay: ufs_patch=applied")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
