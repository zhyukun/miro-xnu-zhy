#!/usr/bin/env python3
"""26AJ overlay: give embedded code signatures real CS_SIGNED + platform status.

Applied after 26AI.

  * bsd/kern/mach_loader.c: when load_code_signature() attaches a valid
    embedded LC_CODE_SIGNATURE blob, OR CS_SIGNED into result->csflags and
    mark result->platform_binary=1.  The native-only prelink has no
    AMFI/trust-cache bridge, so the MACF signature hook never adds CS_SIGNED
    and all csb_platform_binary fields stay 0.  Without CS_SIGNED,
    csproc_get_blob() returns NULL and cs_identity_get() returns NULL, which
    is why launchd aborted fsck with "failed to get the code signing identity
    for a boot-task (fsck, /sbin/fsck) errno: 2".
  * bsd/kern/kern_cs.c: csproc_get_platform_binary() returns 1 for every
    process now that real blobs exist again (the 26AI blob-less fallback no
    longer applies once CS_SIGNED is set), keeping CS_PLATFORM_BINARY in
    CS_OPS_STATUS for launchd and all boot-task children.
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

    patch_src = HERE / "overlay/patches/35-miro-26aj-cs-signed-platform.patch"
    patch_dst = board / "patches/xnu/35-miro-26aj-cs-signed-platform.patch"
    shutil.copyfile(patch_src, patch_dst)
    print(f"26AJ overlay: 35-miro-26aj-cs-signed-platform.patch sha256={sha256(patch_dst)[:16]}")

    series = board / "patches/xnu/series"
    lines = series.read_text().splitlines(keepends=True)
    entry = "35-miro-26aj-cs-signed-platform.patch\n"
    if not any(line.strip() == entry.strip() for line in lines):
        anchor = None
        for i, line in enumerate(lines):
            if line.strip() == "34-miro-26ai-launchd-complete.patch":
                anchor = i
                break
        if anchor is None:
            raise SystemExit("26AJ overlay: series anchor 34-miro-26ai-launchd-complete.patch missing")
        lines.insert(anchor + 1, entry)
        series.write_text("".join(lines))
    print(f"26AJ overlay: series tail = {[l.strip() for l in lines if l.strip() and not l.startswith('#')][-3:]}")

    patch = patch_dst.read_text()
    for marker in (
        "result->csflags |= blob->csb_flags | CS_SIGNED;",
        "result->platform_binary = 1;",
        "MIRO 26AJ: this native-only kernel has no AMFI/trust-cache bridge",
    ):
        if marker not in patch:
            raise SystemExit(f"26AJ overlay: self-check missing marker {marker}")
    print("26AJ overlay: applied and self-checked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
