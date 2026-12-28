#!/usr/bin/env python3
"""Apply the 26O candidate overlay onto a prepared UniXNU-miro CI tree.

Run AFTER ci-26M-接线包/apply-26m-overlay.py (which has already patched board.toml,
miro_defconfig and scripts/build-xnu-4k-baseline.sh).  This script:
  1. applies the UFS wait-volume-exposed patch to drivers/MiroUfs/MiroUfs.cpp
     (requires the 26N source hash; idempotent if the marker is already present);
  2. copies the read-only probe sources/scripts and the BootLog hook version into the tree;
  3. optionally (--buttons-probe / --tsens-probe) adds the probe builder to board.toml,
     the CONFIG_XNU_MIRO_* switch + archive to miro_defconfig, and the force_load branch
     to scripts/build-xnu-4k-baseline.sh.
Probes default off: the tree then behaves like 26N for those peripherals while still
containing the weak BootLog hooks (the CI stubs provide weak definitions).
"""
import argparse
import hashlib
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
UFS_SHA = "aae1f54cb8b9fc1056be35f9add6903f3599e2c7b42206f27a9f77209da255a3"
BOOTLOG_HOOKS = ("miro_buttons_probe", "miro_tsens_probe")
OVERLAY_FILES = [
    "drivers/MiroSpmi/MiroSpmi.c",
    "drivers/MiroSpmi/MiroSpmi.h",
    "drivers/MiroSpmi/MiroSpmiBoard.h",
    "drivers/MiroButtons/MiroButtons.c",
    "drivers/MiroButtons/MiroButtons.h",
    "drivers/MiroButtons/MiroButtonsBoard.h",
    "drivers/MiroCpuFreq/MiroTsens.c",
    "drivers/MiroCpuFreq/MiroTsens.h",
    "package/MiroButtonsProbe.c",
    "package/MiroTsensProbe.c",
    "scripts/build-miro-buttons-probe.py",
    "scripts/build-miro-tsens-probe.py",
    "package/BootLog.c",
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_overlay(board: Path) -> tuple[int, int]:
    changed = 0
    for rel in OVERLAY_FILES:
        src = HERE / "overlay" / rel
        if not src.is_file():
            raise SystemExit(f"overlay missing {rel}")
        dst = board / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists() or dst.read_bytes() != src.read_bytes():
            shutil.copy2(src, dst)
            changed += 1
    return changed, len(OVERLAY_FILES)


def apply_ufs_patch(board: Path) -> str:
    ufs = board / "drivers/MiroUfs/MiroUfs.cpp"
    if not ufs.is_file():
        raise SystemExit(f"missing {ufs}")
    text = ufs.read_text(errors="replace")
    if "volumeExposed ()" in text:
        return "already-applied"
    got = sha256(ufs)
    if got != UFS_SHA:
        raise SystemExit(f"MiroUfs.cpp sha256 {got[:16]} != 26N {UFS_SHA[:16]}; refusing to patch")
    patch = HERE / "patch/miro-ufs-wait-volume-exposed.patch"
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
    return "applied"


def insert_board_archive(board: Path, builder: str) -> bool:
    p = board / "board.toml"
    t = p.read_text()
    if builder in t:
        return False
    m = t.find("archives = [")
    if m < 0:
        raise SystemExit("board.toml: archives = [ not found")
    end = t.find("]", m)
    if end < 0:
        raise SystemExit("board.toml: archives list not closed")
    block = t[m:end]
    line = f'  "{builder}",\n'
    if not block.rstrip().endswith(","):
        t = t[:end].rstrip() + ",\n" + line + t[end:]
    else:
        t = t[:end] + line + t[end:]
    p.write_text(t)
    return True


def append_defconfig(board: Path, content: str) -> bool:
    p = board / "configs/miro_defconfig"
    t = p.read_text()
    marker = content.splitlines()[0]
    if marker in t:
        return False
    if not t.endswith("\n"):
        t += "\n"
    p.write_text(t + "\n# 26O optional read-only probe archive.\n" + content)
    return True


def insert_baseline_branch(board: Path, env_name: str, archive_var: str,
                           archive_config: str, archive_default: str) -> bool:
    p = board / "scripts/build-xnu-4k-baseline.sh"
    t = p.read_text()
    if env_name in t:
        return False
    anchor = '  KERNEL_EXTRA_ARCHIVES="$KERNEL_EXTRA_ARCHIVES ${XNU_EXTRA_LD_ARCHIVES:-}"'
    if anchor not in t:
        raise SystemExit(f"baseline script: anchor not found for {env_name}")
    branch = f'''  if [ "${{{env_name}:-0}}" = 1 ]; then
    {archive_var}=${{{archive_config}:-{archive_default}}}
    test -f "${archive_var}"
    KERNEL_EXTRA_ARCHIVES="$KERNEL_EXTRA_ARCHIVES -Wl,-force_load,${archive_var}"
    KERNEL_ARCHIVE_DEPENDENCIES="$KERNEL_ARCHIVE_DEPENDENCIES ${archive_var}"
  fi
'''
    t = t.replace(anchor, branch + anchor, 1)
    p.write_text(t)
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--board", required=True)
    ap.add_argument("--buttons-probe", action="store_true")
    ap.add_argument("--tsens-probe", action="store_true")
    args = ap.parse_args()
    board = Path(args.board).resolve()
    if not (board / "board.toml").is_file():
        raise SystemExit(f"not a UniXNU-miro tree: {board}")
    # Sanity: 26M overlay must be in place first (BootLog hook base + display branch).
    for rel in ("drivers/MiroFramebuffer/MiroDrivers.h",
                "scripts/build-miro-framebuffer.py"):
        if not (board / rel).is_file():
            raise SystemExit(f"26M overlay missing {rel}; run apply-26m-overlay.py first")
    changed, total = copy_overlay(board)
    bootlog = (board / "package/BootLog.c").read_text(errors="replace")
    for hook in BOOTLOG_HOOKS:
        if hook not in bootlog:
            raise SystemExit(f"overlay BootLog.c lacks {hook} hook")
    ufs_state = apply_ufs_patch(board)
    toml_buttons = toml_tsens = False
    def_buttons = def_tsens = False
    base_buttons = base_tsens = False
    if args.buttons_probe:
        toml_buttons = insert_board_archive(board, "build-miro-buttons-probe.py")
        def_buttons = append_defconfig(
            board,
            'CONFIG_XNU_MIRO_KEYS_PROBE=y\n'
            'CONFIG_XNU_MIRO_KEYS_PROBE_ARCHIVE="{tree}/build/miro-buttons/libMiroButtons.a"\n')
        base_buttons = insert_baseline_branch(
            board, "XNU_MIRO_KEYS_PROBE", "MIRO_BUTTONS_PROBE_ARCHIVE",
            "XNU_MIRO_KEYS_PROBE_ARCHIVE", "$ROOT/build/miro-buttons/libMiroButtons.a")
    if args.tsens_probe:
        toml_tsens = insert_board_archive(board, "build-miro-tsens-probe.py")
        def_tsens = append_defconfig(
            board,
            'CONFIG_XNU_MIRO_TSENS_PROBE=y\n'
            'CONFIG_XNU_MIRO_TSENS_PROBE_ARCHIVE="{tree}/build/miro-tsens/libMiroTsens.a"\n')
        base_tsens = insert_baseline_branch(
            board, "XNU_MIRO_TSENS_PROBE", "MIRO_TSENS_PROBE_ARCHIVE",
            "XNU_MIRO_TSENS_PROBE_ARCHIVE", "$ROOT/build/miro-tsens/libMiroTsens.a")
    print(f"26O overlay: copied={changed} files (of {total}), ufs_patch={ufs_state}")
    print(f"buttons_probe={int(args.buttons_probe)} toml={toml_buttons} defconfig={def_buttons} baseline={base_buttons}")
    print(f"tsens_probe={int(args.tsens_probe)} toml={toml_tsens} defconfig={def_tsens} baseline={base_tsens}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())