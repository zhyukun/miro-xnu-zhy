#!/bin/bash
# 26AO Data seed (macOS runner, owner-preserving): invoked by ci/build-26.sh
# when OS_VER=seed.  Runs as the GitHub Actions runner; uses sudo for
# hdiutil -owners on, chown to _logd 272:272, and diskutil APFS resize.
set -euo pipefail

KIT="$(cd "$(dirname "$0")" && pwd)"
ROOT="${ROOT:-$HOME/k80pro}"
WORK="$ROOT/seed-26AO"
OSM="$WORK/osmount"
DMG_DIR="$WORK/dmg"
IPSW="$WORK/21H461.ipsw"
IPSW_URL="https://updates.cdn-apple.com/2025SpringFCS/fullrestores/122-77166/DCA6CFE8-90E9-4B92-880D-3DE171798E40/iPad_Pro_HFR_17.7.11_21H461_Restore.ipsw"
OS_DMG="044-76040-038.dmg"
OS_DMG_SHA256="3f99b859c9728379110b66657c7b15285bcb1925ad8b5726542e2cdcf8b1028d"
UNIXNU_REPO="https://github.com/UniXNU/UniXNU"
UNIXNU_SHA="8542980d02b4d2cc5c32ee3542de1760b2562aac"
PY="$(command -v python3)"

say() { printf '\n=== %s\n' "$*"; }

cleanup() {
  if [ -n "${OSM:-}" ] && [ -d "$OSM" ]; then
    sudo hdiutil detach "$OSM" -force >/dev/null 2>&1 || true
  fi
}

main() {
  trap cleanup EXIT
  mkdir -p "$ROOT/artifacts" "$WORK"

  say "1/6 拉取 UniXNU（packed_ramdisk.py / seed-data-grow.py）"
  if [ ! -d "$WORK/UniXNU/.git" ]; then
    git init -q "$WORK/UniXNU"
    git -C "$WORK/UniXNU" remote add origin "$UNIXNU_REPO"
  fi
  git -C "$WORK/UniXNU" fetch --depth 1 origin "$UNIXNU_SHA" || {
    sleep 10
    git -C "$WORK/UniXNU" fetch --depth 1 origin "$UNIXNU_SHA"
  }
  git -C "$WORK/UniXNU" checkout -q FETCH_HEAD
  echo "→ fetch DarwinBoot submodule (packed_ramdisk.py)"
  git -C "$WORK/UniXNU" submodule update --init --depth 1 -- drivers/DarwinBoot || {
    sleep 10
    git -C "$WORK/UniXNU" submodule update --init --depth 1 -- drivers/DarwinBoot
  }
  test -f "$WORK/UniXNU/drivers/DarwinBoot/Test/packed_ramdisk.py"
  cp "$KIT/ci-26AO-seed-kit/make-data-seed-fixed.py" "$WORK/UniXNU/scripts/make-data-seed.py"
  "$PY" -m py_compile "$WORK/UniXNU/scripts/make-data-seed.py"
  shasum -a 256 "$KIT/ci-26AO-seed-kit/make-data-seed-fixed.py" "$WORK/UniXNU/scripts/make-data-seed.py"
  echo "python: $PY ($("$PY" --version 2>&1))"

  say "2/6 下载 21H461 restore IPSW"
  curl -fL --retry 3 --retry-all-errors -o "$IPSW" "$IPSW_URL"
  ls -l "$IPSW"
  df -h "$WORK"

  say "3/6 解出 OS volume dmg 并校验"
  member=$(unzip -Z1 "$IPSW" | grep -F "$OS_DMG" | head -1 || true)
  echo "member=$member"
  if [ -z "$member" ]; then
    echo "no $OS_DMG inside the IPSW"
    unzip -Z1 "$IPSW" | head -30 || true
    exit 1
  fi
  mkdir -p "$DMG_DIR"
  unzip -q -o "$IPSW" "$member" -d "$DMG_DIR"
  dmg=$(find "$DMG_DIR" -name "$OS_DMG" | head -1)
  echo "dmg=$dmg"
  echo "$OS_DMG_SHA256  $dmg" | shasum -a 256 -c -
  rm -f "$IPSW"
  df -h "$WORK"

  say "4/6 以 root + -owners on 只读挂载 OS volume"
  mkdir -p "$OSM"
  sudo hdiutil attach -readonly -nobrowse -owners on -mountpoint "$OSM" "$dmg"
  test -f "$OSM/sbin/launchd"
  test -d "$OSM/private/var"
  echo "-- source ownership (numeric) --"
  ls -ldn "$OSM/private/var/db/diagnostics" "$OSM/private/var/mobile" "$OSM/private/var/tmp" || true
  sudo du -sh "$OSM/private/var" || true

  say "5/6 生成 8 GiB owner-preserving Data seed"
  rm -f "$ROOT/artifacts/miro-data.dbr"
  sudo "$PY" "$WORK/UniXNU/scripts/make-data-seed.py" "$OSM" "$ROOT/artifacts/miro-data.dbr" \
    --gib 8 --build 21H461 --skip-setup
  sudo chown "$(id -un):$(id -gn)" "$ROOT/artifacts/miro-data.dbr"
  ls -l "$ROOT/artifacts/miro-data.dbr"

  say "6/6 报告与只读复核"
  "$PY" - "$WORK/UniXNU" "$ROOT/artifacts/miro-data.dbr" <<'PYREPORT'
import hashlib, importlib.util, json, sys, uuid
from pathlib import Path
root = Path(sys.argv[1])
path = Path(sys.argv[2])
spec = importlib.util.spec_from_file_location('packed_ramdisk', root / 'drivers/DarwinBoot/Test/packed_ramdisk.py')
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
blob = path.read_bytes()
logical, extents = mod.regions(blob)
ids = set()
for _, data in extents:
    for at in range(0, len(data), 4096):
        block = data[at:at + 4096]
        if block[32:36] == b'APSB':
            ids.add(str(uuid.UUID(bytes=bytes(block[240:256]))).upper())
report = dict(bytes=len(blob), logical_gib=round(logical / 1024**3, 3),
              sha256=hashlib.sha256(blob).hexdigest(), data_volume_uuid=sorted(ids))
print('SEED-REPORT ' + json.dumps(report, indent=2))
PYREPORT

  sudo hdiutil detach "$OSM" -force || true
  trap - EXIT
  echo "SEED-26AO-DONE"
}

mkdir -p "$ROOT"
main "$@" 2>&1 | tee "$ROOT/build-seed.log"
exit "${PIPESTATUS[0]}"
