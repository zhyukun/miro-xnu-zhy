#!/usr/bin/env python3
"""Apply the 26S overlay on top of the 26R-patched UniXNU-miro tree.

26S moves the 8 GiB DarwinBoot kernel window from the bottom to the top of the
13 GiB high DRAM bank and lists the reserved memory below it as
darwinboot-memory-outside for XNU to adopt (arm_vm_outside_init).

Changes:
  * dts/miro.dts: real 13 GiB bank as dram-base/dram-size source (0x8C0000000 + 0x340000000)
  * board.toml: payload.dram_size = 0x340000000, owned_memory_size stays 8 GiB,
    owned_memory_outside_ranges = 4, corrected root_match_volume_uuid, CTRR property kept
  * patches/xnu/31-miro-memory-outside.patch added to patches/xnu/series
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
    args = ap.parse_args()
    board = Path(args.board).resolve()
    if not (board / "board.toml").is_file():
        raise SystemExit(f"not a UniXNU-miro tree: {board}")

    # 1) dts/miro.dts memory node
    dts = board / "dts/miro.dts"
    t = dts.read_text()
    olds = [
        """    memory@8c0004000 {
        device_type = "memory";
        reg = <0x8 0xc0004000 0x2 0x00000000>;
    };
""",
        """    memory@80000000 {
        device_type = "memory";
        reg = <0x0 0x80000000 0x0 0x80000000>;
    };
""",
    ]
    new = """    memory@8c0000000 {
        device_type = "memory";
        reg = <0x8 0xc0000000 0x3 0x40000000>;
    };
"""
    if new in t:
        print("26S overlay: dts already at 13 GiB bank")
    elif any(old in t for old in olds):
        for old in olds:
            if old in t:
                dts.write_text(t.replace(old, new, 1))
                break
        print("26S overlay: dts memory node -> 0x8c0000000 + 0x340000000")
    else:
        raise SystemExit("26S overlay: unexpected miro.dts memory node")

    # 2) board.toml
    bt = board / "board.toml"
    original = bt.read_text()
    lines = original.splitlines(True)
    out = []
    done_dram = done_outside = done_uuid = done_ctrr = False
    has_ctrr = "kernel-ctrr-to-be-enabled" in original
    for line in lines:
        if line.startswith("dram_size = "):
            out.append('dram_size = "0x340000000"\n')
            done_dram = True
            continue
        if line.startswith("owned_memory_outside_ranges = "):
            continue
        if line.startswith("owned_memory_size = "):
            out.append('owned_memory_size = "0x200000000"\n')
            out.append("owned_memory_outside_ranges = 4\n")
            done_outside = True
            continue
        if line.startswith("root_match_volume_uuid = "):
            out.append('root_match_volume_uuid = "F7D783DC-C2F6-456B-B0D4-89E99E5B1EF0"\n')
            done_uuid = True
            continue
        if line.startswith("amfi-only-platform-code = "):
            out.append(line)
            if not has_ctrr:
                out.append("kernel-ctrr-to-be-enabled = 1\n")
            done_ctrr = True
            continue
        out.append(line)
    if has_ctrr:
        done_ctrr = True
    if not (done_dram and done_outside and done_uuid and done_ctrr):
        raise SystemExit(
            "26S overlay: board.toml anchors failed "
            f"dram={done_dram} outside={done_outside} uuid={done_uuid} ctrr={done_ctrr}"
        )
    bt.write_text("".join(out))
    print("26S overlay: board.toml dram_size=0x340000000 outside=4 ctrr=1 uuid fixed")

    # 3) XNU patch + series
    src = HERE / "overlay/patches/xnu/31-miro-memory-outside.patch"
    if not src.is_file():
        raise SystemExit(f"26S overlay: missing {src}")
    dst = board / "patches/xnu/31-miro-memory-outside.patch"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    series = board / "patches/xnu/series"
    st = series.read_text()
    if "31-miro-memory-outside.patch" not in st:
        if "30-miro-darwin26.patch\n" not in st:
            raise SystemExit("26S overlay: 30-miro-darwin26.patch missing from series")
        st = st.replace(
            "30-miro-darwin26.patch\n",
            "30-miro-darwin26.patch\n31-miro-memory-outside.patch\n",
            1,
        )
        series.write_text(st)
    print(f"26S overlay: 31-miro-memory-outside.patch sha256={sha256(dst)[:16]}")

    # 4) self-check
    dts_text = dts.read_text()
    bt_text = bt.read_text()
    for marker in ("memory@8c0000000", "<0x8 0xc0000000 0x3 0x40000000>"):
        if marker not in dts_text:
            raise SystemExit(f"self-check missing dts marker {marker}")
    for marker in (
        'dram_size = "0x340000000"',
        "owned_memory_outside_ranges = 4",
        "kernel-ctrr-to-be-enabled = 1",
        "F7D783DC-C2F6-456B-B0D4-89E99E5B1EF0",
    ):
        if marker not in bt_text:
            raise SystemExit(f"self-check missing board.toml marker {marker}")
    patch_text = dst.read_text()
    for marker in ("darwinboot-memory-outside", "8 << 30"):
        if marker not in patch_text:
            raise SystemExit(f"self-check missing patch marker {marker}")
    print("26S overlay: applied and self-checked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
