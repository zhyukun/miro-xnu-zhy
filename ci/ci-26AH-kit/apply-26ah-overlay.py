#!/usr/bin/env python3
"""26AH overlay: make launchd PID 1 pass the hostname sysctl platform-binary
check without AMFI/cs_blob, and add PID1 EPERM syscall diagnostics.

Applied after 26AG.

  * bsd/kern/kern_cs.c: csproc_get_platform_binary() returns 1 for PID 1.
    Launchd is a platform binary on iOS, but this native-only kernel has no
    code-signing blob, so sysctl_hostname() denies its startup
    sysctlbyname("kern.hostname", write "localhost") with EPERM. launchd's
    fatal-errno helper then calls __os_assert_log(1) -> __os_crash at
    launchd + 0x57474.
  * bsd/dev/arm/systemcalls.c: print each distinct syscall that returns EPERM
    to PID 1, with saved user PC/LR, so any next permission failure is named
    directly by the kernel console log.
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

    patch_src = HERE / "overlay/patches/33-miro-26ah-pid1-platform.patch"
    patch_dst = board / "patches/xnu/33-miro-26ah-pid1-platform.patch"
    shutil.copyfile(patch_src, patch_dst)
    print(f"26AH overlay: 33-miro-26ah-pid1-platform.patch sha256={sha256(patch_dst)[:16]}")

    series = board / "patches/xnu/series"
    lines = series.read_text().splitlines(keepends=True)
    entry = "33-miro-26ah-pid1-platform.patch\n"
    if not any(line.strip() == entry.strip() for line in lines):
        anchor = None
        for i, line in enumerate(lines):
            if line.strip() == "32-miro-26ag-sandbox-panic.patch":
                anchor = i
                break
        if anchor is None:
            raise SystemExit("26AH overlay: series anchor 32-miro-26ag-sandbox-panic.patch missing")
        lines.insert(anchor + 1, entry)
        series.write_text("".join(lines))
    print(f"26AH overlay: series tail = {[l.strip() for l in lines if l.strip() and not l.startswith('#')][-3:]}")

    patch = patch_dst.read_text()
    for marker in (
        "MIRO 26AH: this native-only kernel has no AMFI/trust-cache bridge",
        "if (p != NULL && proc_getpid(p) == 1)",
        "MIRO PID1 EPERM syscall=%u pc=0x%llx lr=0x%llx",
        "static uint8_t miro_pid1_eperm_logged[1024]",
    ):
        if marker not in patch:
            raise SystemExit(f"26AH overlay: self-check missing marker {marker}")
    print("26AH overlay: applied and self-checked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
