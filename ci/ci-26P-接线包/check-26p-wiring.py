#!/usr/bin/env python3
"""Offline static preflight for the 26P UFS-devfs overlay (no CI trigger, no device access)."""
import hashlib
import sys
from pathlib import Path

BUNDLE = Path(__file__).resolve().parent
LOCAL_BOARD = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/home/zhyukun/k80pro/unixnu-miro")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    checks = []

    def check(name, got, want):
        checks.append((got == want, name, got, want))

    patch = (BUNDLE / "patch/miro-ufs-defer-devfs-node.patch").read_text()
    for marker in ("exposeVolumeLocked ()", "nativeUfsDevfsMounted ()",
                   "removeProperty (kIOBSDNameKey)", "waiting for /dev mount",
                   "for (unsigned attempt = 0; attempt <= 100; attempt++)",
                   "IOSleep (100);", "candidate != static_cast<dev_t> (makedev"):
        check("patch marker " + marker[:32], marker in patch, True)
    check("fallback removed in patch", "-      candidate = static_cast<dev_t> (makedev" in patch, True)
    script = (BUNDLE.parent / "build-26P.sh").read_text()
    pos_26o = script.find("apply-26o-overlay.py")
    pos_26p = script.find("apply-26p-overlay.py")
    pos_build = script.find("6/6 构建内核")
    check("26O hook exists", pos_26o > 0, True)
    check("26P hook after 26O", pos_26p > 0 and pos_26o < pos_26p, True)
    check("26P hook before build", 0 < pos_26p < pos_build, True)
    handoff = Path("/tmp/miro-ci-26m/ci/build-26.sh").read_text()
    check("build-26.sh hands off to 26P", "build-26P.sh" in handoff, True)
    ufs = LOCAL_BOARD / "drivers/MiroUfs/MiroUfs.cpp"
    if ufs.is_file() and "exposeVolumeLocked ()" in ufs.read_text(errors="replace"):
        check("local applied MiroUfs hash", sha256(ufs),
              "e4d02b007e675f1f4a60c0a73dd92fd96b370762aaad9262fa683501b12a0c17")
    bad = [c for c in checks if not c[0]]
    for ok, name, got, want in checks:
        print(f"{'ok  ' if ok else 'FAIL'} {name}: {got} (want {want})")
    print(f"\n{len(checks) - len(bad)}/{len(checks)} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
