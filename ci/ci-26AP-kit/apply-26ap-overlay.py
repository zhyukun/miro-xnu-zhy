#!/usr/bin/env python3
"""26AP overlay: create/repair the Data tree before launchd starts.

Applied after 26AJ and the 31/32 diagnostic overlays.

  * bsd/kern/kern_exec.c: after native_owner_data_prepare mounts the Data
    seed at /private/var (stage 4), create missing directories and force
    the libtrace log-store directories (/private/var/db/diagnostics,
    diagnostics/timesync, uuidtext) to _logd 272:272 mode 0711 even when
    they already exist with the wrong owner.  Prints MIRO-DIRS counters.
  * bsd/kern/kern_exit.c: if logd still exits via a signal, print the
    existing MIRO-CRASH registers/backtrace for it.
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
        raise SystemExit(f"not a UniXNU-miro tree: {args.board}")

    patch_src = HERE / "overlay/patches/36-miro-26ap-data-dirs.patch"
    patch_dst = board / "patches/xnu/36-miro-26ap-data-dirs.patch"
    shutil.copyfile(patch_src, patch_dst)
    print(f"26AP overlay: 36-miro-26ap-data-dirs.patch sha256={sha256(patch_dst)[:16]}")

    series = board / "patches/xnu/series"
    lines = series.read_text().splitlines(keepends=True)
    entry = "36-miro-26ap-data-dirs.patch\n"
    if not any(line.strip() == entry.strip() for line in lines):
        # Append after the last active (non-comment, non-blank) entry so
        # 36 is applied after 26AJ, 31-no-amfi and 32-owner-cache-diag.
        anchor = -1
        for i, line in enumerate(lines):
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                anchor = i
        if anchor < 0:
            raise SystemExit("26AP overlay: series has no active entries")
        lines.insert(anchor + 1, entry)
        series.write_text("".join(lines))
    print(f"26AP overlay: series tail = {[l.strip() for l in lines if l.strip() and not l.startswith('#')][-4:]}")

    patch = patch_dst.read_text()
    for marker in (
        "miro_data_dirs_seed",
        "MIRO-DIRS made=%u existed=%u fixed=%u failed=%u",
        "/private/var/db/diagnostics/timesync",
        "/private/var/db/uuidtext",
        "MIRO-LOGD exit status %d",
        "miro_crash_log(p->p_comm",
    ):
        if marker not in patch:
            raise SystemExit(f"26AP overlay: self-check missing marker {marker}")
    print("26AP overlay: applied and self-checked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
