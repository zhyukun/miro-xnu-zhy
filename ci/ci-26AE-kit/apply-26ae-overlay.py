#!/usr/bin/env python3
"""26AE overlay: Data-volume diagnostics + panic-time oops flush + optional wait.

Applied after 26R/26S. Adds:
  * NativeRamBlock start/seed/attachStore diagnostics (screen + oops)
  * miro-data-wait=<ms> retry loop for seed lookup (volume/BSD node late publish)
  * XNU Data-mount diagnostics before/after seed lookup and mount
  * panic-time miro_log_oops_flush(), so logs shorter than the 48 KiB threshold
    still land in the oops partition (OOPSLOG1).
"""
import argparse
import hashlib
import shutil
from pathlib import Path

import re

_HUNK = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$')


def fix_hunks(path: Path) -> int:
    lines = path.read_text().splitlines(keepends=True)
    out = []
    i = 0
    changed = 0
    while i < len(lines):
        line = lines[i]
        m = _HUNK.match(line.rstrip('\n'))
        if not m:
            out.append(line); i += 1; continue
        old_start, old_cnt, new_start, new_cnt, tail = m.groups()
        old_cnt = 1 if old_cnt is None else int(old_cnt)
        new_cnt = 1 if new_cnt is None else int(new_cnt)
        j = i + 1
        oc = nc = 0
        while j < len(lines):
            l = lines[j]
            if l.startswith('@@ ') or l.startswith('diff --git '):
                break
            if l.startswith('--- ') and j + 1 < len(lines) and lines[j + 1].startswith('+++ '):
                break
            if l.startswith('+') and not l.startswith('+++'):
                nc += 1
            elif l.startswith('-') and not l.startswith('---'):
                oc += 1
            elif l.startswith('\\'):
                pass
            else:
                oc += 1; nc += 1
            j += 1
        if oc != old_cnt or nc != new_cnt:
            out.append(f'@@ -{old_start},{oc} +{new_start},{nc} @@{tail}\n')
            changed += 1
        else:
            out.append(line)
        out.extend(lines[i + 1:j])
        i = j
    path.write_text(''.join(out))
    return changed

HERE = Path(__file__).resolve().parent


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def rep(text: str, old: str, new: str, what: str) -> str:
    if old not in text:
        raise SystemExit(f"26AE overlay: anchor missing: {what}")
    return text.replace(old, new, 1)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--board", required=True)
    ap.add_argument("--unixnu", required=True)
    args = ap.parse_args()
    board = Path(args.board).resolve()
    unixnu = Path(args.unixnu).resolve()
    if not (board / "board.toml").is_file():
        raise SystemExit(f"not a UniXNU-miro tree: {board}")
    if not (unixnu / "patches/xnu-12377/offline-owner-systemos-mount.patch").is_file():
        raise SystemExit(f"not a UniXNU tree: {unixnu}")

    # 1) NativeRamBlock overlay (diagnostics + wait loop)
    src = HERE / "overlay/RamBlock/NativeRamBlock.cpp"
    dst = board / "drivers/RamBlock/NativeRamBlock.cpp"
    shutil.copyfile(src, dst)
    print(f"26AE overlay: NativeRamBlock.cpp sha256={sha256(dst)[:16]}")

    # 2) XNU patch: Data mount diagnostics in upstream offline-owner patch
    pp = unixnu / "patches/xnu-12377/offline-owner-systemos-mount.patch"
    t = pp.read_text()
    if "MIRO DATA lookup" not in t:
        t = rep(
            t,
            "+extern int native_ram_block_volume_seed(const char *, dev_t *, char *, size_t, uint64_t *, uint64_t *, uint8_t *);\n",
            "+extern int native_ram_block_volume_seed(const char *, dev_t *, char *, size_t, uint64_t *, uint64_t *, uint8_t *);\n"
            "+extern volatile uint32_t native_ram_block_ready;\n"
            "+extern volatile uint64_t native_ram_block_bytes;\n"
            "+extern volatile uint32_t native_data_persist_state;\n",
            "offline-owner externs",
        )
        t = rep(
            t,
            "+#if defined(XNU_NATIVE_RAM_BLOCK) && XNU_NATIVE_RAM_BLOCK\n"
            "+\t/* The typed provider supplies logical seed identity for both dense and\n"
            "+\t * sparse media. A sparse disk has no contiguous logical-byte address. */\n"
            "+\tif (!native_ram_block_volume_seed(XNU_OWNER_DATA_VOLUME_UUID, &device, device_path,\n"
            "+\t    sizeof(device_path), &base, &size, native_owner_data_seed_sha256)) { error = ENOENT; goto done; }\n",
            "+#if defined(XNU_NATIVE_RAM_BLOCK) && XNU_NATIVE_RAM_BLOCK\n"
            "+\t/* The typed provider supplies logical seed identity for both dense and\n"
            "+\t * sparse media. A sparse disk has no contiguous logical-byte address. */\n"
            "+\tprintf(\"MIRO DATA lookup uuid=%s ram_ready=%u ram_bytes=%llu persist=%u\\n\",\n"
            "+\t    XNU_OWNER_DATA_VOLUME_UUID, native_ram_block_ready, native_ram_block_bytes,\n"
            "+\t    native_data_persist_state);\n"
            "+\tif (!native_ram_block_volume_seed(XNU_OWNER_DATA_VOLUME_UUID, &device, device_path,\n"
            "+\t    sizeof(device_path), &base, &size, native_owner_data_seed_sha256)) {\n"
            "+\t\tprintf(\"MIRO DATA seed failed ram_ready=%u ram_bytes=%llu persist=%u\\n\",\n"
            "+\t\t    native_ram_block_ready, native_ram_block_bytes, native_data_persist_state);\n"
            "+\t\terror = ENOENT; goto done;\n"
            "+\t}\n"
            "+\tprintf(\"MIRO DATA seed ok dev=%d path=%s base=%llx size=%llx\\n\",\n"
            "+\t    (int)device, device_path, base, size);\n",
            "offline-owner seed lookup",
        )
        t = rep(
            t,
            "+\tnative_owner_data_stage = 2;\n"
            "+\terror = mount(p, &request, &result);\n"
            "+\tif (error) goto done;\n"
            "+\tnative_owner_data_stage = 3;\n",
            "+\tnative_owner_data_stage = 2;\n"
            "+\tprintf(\"MIRO DATA mounting %s\\n\", device_path);\n"
            "+\terror = mount(p, &request, &result);\n"
            "+\tif (error) { printf(\"MIRO DATA mount failed err=%d stage=%d\\n\", error, native_owner_data_stage); goto done; }\n"
            "+\tprintf(\"MIRO DATA mount returned ok stage=%d\\n\", native_owner_data_stage);\n"
            "+\tnative_owner_data_stage = 3;\n",
            "offline-owner mount",
        )
        t = rep(
            t,
            "+\tint data_error = native_owner_data_prepare(p, (user_addr_t)scratch_addr);\n"
            "+\tif (data_error) panic(\"offline scratch Data mount failed: %d\", data_error);\n",
            "+\tint data_error = native_owner_data_prepare(p, (user_addr_t)scratch_addr);\n"
            "+\tif (data_error) {\n"
            "+\t\tprintf(\"MIRO DATA panic err=%d stage=%d persist=%u ram_ready=%u\\n\",\n"
            "+\t\t    data_error, native_owner_data_stage, native_data_persist_state, native_ram_block_ready);\n"
            "+\t\tpanic(\"offline scratch Data mount failed: %d\", data_error);\n"
            "+\t}\n",
            "load_init_program panic",
        )
        pp.write_text(t)
        print("26AE overlay: offline-owner hunk headers fixed:", fix_hunks(pp))
    print(f"26AE overlay: offline-owner-systemos-mount.patch sha256={sha256(pp)[:16]}")

    # 3) Board patch 30: export miro_log_oops_flush and call it on panic
    p30 = board / "patches/xnu/30-miro-darwin26.patch"
    t = p30.read_text()
    if "miro_log_oops_flush(void);" not in t.split("PE_panic_hook", 1)[-1].split("}", 1)[0]:
        t = rep(
            t,
            "+static void\n+miro_log_oops_flush(void)\n+{",
            "+void\n+miro_log_oops_flush(void)\n+{",
            "miro_log_oops_flush static",
        )
        t = rep(
            t,
            "+extern void miro_log_flush(const char *reason);\n+\n void\n-PE_panic_hook(const char *str __unused)\n+PE_panic_hook(const char *str)\n {\n \tif (PE_arm_debug_panic_hook != NULL) {\n \t\tPE_arm_debug_panic_hook(str);\n \t}\n+\tmiro_log_flush(str ? str : \"panic\");\n }\n",
            "+extern void miro_log_flush(const char *reason);\n+extern void miro_log_oops_flush(void);\n+\n void\n-PE_panic_hook(const char *str __unused)\n+PE_panic_hook(const char *str)\n {\n \tif (PE_arm_debug_panic_hook != NULL) {\n \t\tPE_arm_debug_panic_hook(str);\n \t}\n+\tmiro_log_flush(str ? str : \"panic\");\n+\tmiro_log_oops_flush();\n }\n",
            "PE_panic_hook oops flush",
        )
        p30.write_text(t)
        print("26AE overlay: patch30 hunk headers fixed:", fix_hunks(p30))
    print(f"26AE overlay: 30-miro-darwin26.patch sha256={sha256(p30)[:16]}")

    # 4) self checks
    ram = dst.read_text()
    for marker in ("NativeRamBlock: start enter", "NativeRamBlock: seed lookup", "miro-data-wait", "attachStore mode="):
        if marker not in ram:
            raise SystemExit(f"self-check missing NativeRamBlock marker {marker}")
    xpp = pp.read_text()
    for marker in ("MIRO DATA lookup", "MIRO DATA seed ok", "MIRO DATA mount failed", "MIRO DATA panic"):
        if marker not in xpp:
            raise SystemExit(f"self-check missing XNU marker {marker}")
    p30t = p30.read_text()
    for marker in ("+void\n+miro_log_oops_flush(void)", "+extern void miro_log_oops_flush(void);", "+\tmiro_log_oops_flush();"):
        if marker not in p30t:
            raise SystemExit(f"self-check missing patch30 marker {marker}")
    print("26AE overlay: applied and self-checked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
