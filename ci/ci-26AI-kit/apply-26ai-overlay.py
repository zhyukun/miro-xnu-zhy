#!/usr/bin/env python3
"""26AI overlay: fill in the rest of what launchd PID 1 depends on, in one go.

Applied after 26AH.

  * security/mac_base.c: the native-only prelink has no Sandbox policy, so
    26AG only shimmed Sandbox call 67. launchd/xpcproxy also issue other
    Sandbox calls (sandbox_check, extension consume/release, profile apply,
    spawn attributes); return 0 for every Sandbox operation so none of them
    fails with ENOPOLICY. Keep the exact call=67 log line.
  * bsd/kern/kern_cs.c: every process without a cs_blob (all Apple rootfs
    executables on this native-only kernel) is treated as a platform binary,
    so launchd's xpcproxy/service children keep the platform property too.
  * iokit/bsddev/IOKitBSDInit.cpp + iokit/Kernel/IOUserClient.cpp: synthesize
    launchd PID 1's real embedded entitlements (extracted from launchd's own
    LC_CODE_SIGNATURE: roots_installed read-write, vfs.pivot-root, spawn
    subsystem root, trust-cache string entitlement, nvram/system-override,
    signal delegation, etc.) when AMFI is absent. Other processes still see
    no entitlement.
  * bsd/dev/arm/systemcalls.c: keep the 26AH EPERM diagnostic and add a
    companion log for the first non-EPERM failure of every PID 1 syscall
    (MIRO PID1 ERR errno=... syscall=... pc=... lr=...).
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

    patch_src = HERE / "overlay/patches/34-miro-26ai-launchd-complete.patch"
    patch_dst = board / "patches/xnu/34-miro-26ai-launchd-complete.patch"
    shutil.copyfile(patch_src, patch_dst)
    print(f"26AI overlay: 34-miro-26ai-launchd-complete.patch sha256={sha256(patch_dst)[:16]}")

    series = board / "patches/xnu/series"
    lines = series.read_text().splitlines(keepends=True)
    entry = "34-miro-26ai-launchd-complete.patch\n"
    if not any(line.strip() == entry.strip() for line in lines):
        anchor = None
        for i, line in enumerate(lines):
            if line.strip() == "33-miro-26ah-pid1-platform.patch":
                anchor = i
                break
        if anchor is None:
            raise SystemExit("26AI overlay: series anchor 33-miro-26ah-pid1-platform.patch missing")
        lines.insert(anchor + 1, entry)
        series.write_text("".join(lines))
    print(f"26AI overlay: series tail = {[l.strip() for l in lines if l.strip() and not l.startswith('#')][-3:]}")

    patch = patch_dst.read_text()
    for marker in (
        "MIRO 26AI: the native-only prelink has no com.apple.security.sandbox",
        "MIRO 26AI: with no AMFI/trust-cache bridge every executable loaded from",
        "MIRO 26AI: launchd's own code signature lists the platform entitlements",
        "MIRO PID1 ERR errno=%d syscall=%u pc=0x%llx lr=0x%llx",
        "miro_launchd_entitlement_boolean",
        "com.apple.private.pmap.load-trust-cache",
    ):
        if marker not in patch:
            raise SystemExit(f"26AI overlay: self-check missing marker {marker}")
    print("26AI overlay: applied and self-checked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
