#!/usr/bin/env python3
"""26AG overlay: keep launchd alive without the missing Sandbox MAC policy, and
give panic code a local embedded panic header when the boot DT has no region.

Applied after 26AE/26AF.

  * security/mac_base.c: answer Sandbox syscall 67 (container expected query)
    with success and zeroed outputs, so libsystem_containermanager's
    _container_init() does not exit launchd PID 1 with namespace 18/subcode 2.
    The libsystem_sandbox wrapper zeroes both output slots before the syscall,
    so returning 0 without copyout makes both "container expected" flags false.
  * pexpert/arm/pe_init.c: start check_for_panic_log() with a static 128 KiB
    panic header/text fallback. miro's boot DT lacks pram/embedded-panic-log-size,
    leaving gPanicBase/panic_info NULL; a DT panic region still overrides it.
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

    patch_src = HERE / "overlay/patches/32-miro-26ag-sandbox-panic.patch"
    patch_dst = board / "patches/xnu/32-miro-26ag-sandbox-panic.patch"
    shutil.copyfile(patch_src, patch_dst)
    print(f"26AG overlay: 32-miro-26ag-sandbox-panic.patch sha256={sha256(patch_dst)[:16]}")

    series = board / "patches/xnu/series"
    lines = series.read_text().splitlines(keepends=True)
    entry = "32-miro-26ag-sandbox-panic.patch\n"
    if not any(line.strip() == entry.strip() for line in lines):
        anchor = None
        for i, line in enumerate(lines):
            if line.strip() == "31-miro-memory-outside.patch":
                anchor = i
                break
        if anchor is None:
            raise SystemExit("26AG overlay: series anchor 31-miro-memory-outside.patch missing")
        lines.insert(anchor + 1, entry)
        series.write_text("".join(lines))
    print(f"26AG overlay: series tail = {[l.strip() for l in lines if l.strip() and not l.startswith('#')][-3:]}")

    patch = patch_dst.read_text()
    for marker in (
        'strcmp(target, "Sandbox") == 0 && uap->call == 0x43',
        "MIRO SANDBOX shim:",
        "miro_panic_fallback_buf[128 * 1024]",
        "mapped_panic = ml_io_map_wcomb",
    ):
        if marker not in patch:
            raise SystemExit(f"26AG overlay: self-check missing marker {marker}")
    print("26AG overlay: applied and self-checked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
