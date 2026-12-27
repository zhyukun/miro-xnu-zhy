#!/bin/bash
# ============================================================================
# UniXNU / miro (Redmi K80 Pro, SM8750) — iOS 26 内核构建（macOS 上跑）
#
# 为什么在 macOS 上编：
#   xnu-12377 的头文件用 4 参数 __ptrauth(..., "authenticates-null-values")，
#   kalloc_type 还要 __builtin_xnu_type_*；这两个都是 Apple clang 原生内建。
#   Linux 上发行版 clang 18 直接报错，要从源码编一份打过补丁的 LLVM。
#
# 这个脚本做的事：把上游仓库按钉死的提交拉下来 → 打上我们这一夜的改动 →
# 用 xnu-12377.121.6 编出 arm64e 内核。
#
# 用法：  bash ci/build-26.sh
# 变量：  ROOT=~/k80pro  OS_VER=26  JOBS=$(sysctl -n hw.ncpu)
# ============================================================================
set -euo pipefail

KIT="$(cd "$(dirname "$0")" && pwd)"
ROOT="${ROOT:-$HOME/k80pro}"
OS_VER="${OS_VER:-26}"
JOBS="${JOBS:-$(sysctl -n hw.ncpu 2>/dev/null || echo 4)}"

UNIXNU_REPO="https://github.com/UniXNU/UniXNU"
UNIXNU_SHA="8542980d02b4d2cc5c32ee3542de1760b2562aac"
MIRO_REPO="https://github.com/Nanawwa/UniXNU-miro"
MIRO_SHA="70450a8d2644b0fc5dd99c1c27fde7be063dc451"
SM_REPO="https://github.com/IssacL04/UniXNU-sm8750-common"
SM_SHA="feaa135df4763e3c19a155402e6b17b124a12e13"
ARMCPU_SHA="5f3702697ed80fd2e98594de1af7e32b4b77b08b"

XNU_TAG="xnu-12377.121.6"
XNU_TREE="cbd19565e6dc00a2a603abf40673ed27fc1c8f2c"
XNU_LOCAL_SHA="70cff900e5f5248a8205be9cd774d523fbc30dd1"

say() { printf '\n=== %s\n' "$*"; }

fetch_at() { # repo dir sha
  local repo="$1" dir="$2" sha="$3"
  if [ -d "$dir/.git" ]; then
    git -C "$dir" fetch --depth 1 origin "$sha" || true
    git -C "$dir" checkout -q FETCH_HEAD 2>/dev/null || git -C "$dir" checkout -q "$sha"
  else
    git init -q "$dir"
    git -C "$dir" remote add origin "$repo"
    git -C "$dir" fetch --depth 1 origin "$sha"
    git -C "$dir" checkout -q FETCH_HEAD
  fi
  echo "   $dir @ $(git -C "$dir" rev-parse --short HEAD)"
}

mkdir -p "$ROOT"

# ---------------------------------------------------------------- 1. 上游树
say "1/6 拉取 UniXNU"
fetch_at "$UNIXNU_REPO" "$ROOT/unixnu" "$UNIXNU_SHA"
git -C "$ROOT/unixnu" apply -v "$KIT/patch/unixnu.diff"
# 2026-12-27: patches.py rewrites the XNU_OWNER_ROOT_VOLUME_UUID token in XNU source with a
# hardcoded UUID that has two OCR transpositions (456B->4B65, 89E9->899E). Correct it so a
# future BOOT_MANIFEST run uses the real 23G90 OS volume UUID.
perl -pi -e 's/F7D783DC-C2F6-4B65-B0D4-899E9E5B1EF0/F7D783DC-C2F6-456B-B0D4-89E99E5B1EF0/g' "$ROOT/unixnu/scripts/unixnu/patches.py"

say "2/6 拉取 UniXNU-miro（含子模块）"
fetch_at "$MIRO_REPO" "$ROOT/unixnu-miro" "$MIRO_SHA"
git -C "$ROOT/unixnu-miro" -c submodule.fetchJobs=1 submodule update --init --recursive --depth 1 ||
  { sleep 15; git -C "$ROOT/unixnu-miro" -c submodule.fetchJobs=1 submodule update --init --recursive --depth 1; } ||
  { sleep 30; git -C "$ROOT/unixnu-miro" -c submodule.fetchJobs=1 submodule update --init --recursive --depth 1; }
git -C "$ROOT/unixnu-miro" apply -v "$KIT/patch/unixnu-miro.diff"

say "3/6 ArmCpu 切到 platform-sleep-wake 并应用本地改动"
git -C "$ROOT/unixnu-miro/drivers/ArmCpu" fetch --depth 1 origin "$ARMCPU_SHA"
git -C "$ROOT/unixnu-miro/drivers/ArmCpu" checkout -q FETCH_HEAD
git -C "$ROOT/unixnu-miro/drivers/ArmCpu" apply -v "$KIT/patch/armcpu.diff"

# GopFramebuffer（display 类）与 XnuPrelink（prelink 布局）这两个子模块在我们的
# 树上也有未提交的改动，submodule update 只会检出钉死的提交，所以照样用补丁带上。
say "3.05/6 子模块本地改动（GopFramebuffer / XnuPrelink）"
git -C "$ROOT/unixnu-miro/drivers/GopFramebuffer" apply -v "$KIT/patch/gopfb.diff"
git -C "$ROOT/unixnu-miro/kits/XnuPrelink" apply -v "$KIT/patch/xnuprelink.diff"

say "4/6 拉取 UniXNU-sm8750-common 作为 soc 模块"
fetch_at "$SM_REPO" "$ROOT/unixnu-sm8750-26" "$SM_SHA"
git -C "$ROOT/unixnu-sm8750-26" apply -v "$KIT/patch/unixnu-sm8750-26.diff"

# ---------------------------------------------------------------- 2. xnu 源码
say "5/6 准备 $XNU_TAG"
if [ ! -d "$ROOT/feeds/$XNU_TAG" ]; then
  mkdir -p "$ROOT/feeds"
  curl -fL --retry 4 -o "$ROOT/feeds/xnu.tgz" \
    "https://codeload.github.com/apple-oss-distributions/xnu/tar.gz/refs/tags/$XNU_TAG"
  mkdir -p "$ROOT/feeds/$XNU_TAG"
  tar -xzf "$ROOT/feeds/xnu.tgz" -C "$ROOT/feeds/$XNU_TAG" --strip-components=1
  (
    cd "$ROOT/feeds/$XNU_TAG"
    git init -q
    git add -A
    GIT_AUTHOR_NAME=zhyukun  GIT_AUTHOR_EMAIL=zhyukun@local  GIT_AUTHOR_DATE="@1796912563 +0000" \
    GIT_COMMITTER_NAME=zhyukun GIT_COMMITTER_EMAIL=zhyukun@local GIT_COMMITTER_DATE="@1796912563 +0000" \
      git commit -q -m "$XNU_TAG pristine (apple-oss-distributions tarball)"
    git tag "$XNU_TAG"
  )
fi
XNU_DIR="$ROOT/feeds/$XNU_TAG"
XNU_HEAD="$(git -C "$XNU_DIR" rev-parse HEAD)"
XNU_TREE_GOT="$(git -C "$XNU_DIR" rev-parse HEAD^{tree})"
echo "   HEAD=$XNU_HEAD"
echo "   tree=$XNU_TREE_GOT (期望 $XNU_TREE)"
if [ "$XNU_TREE_GOT" != "$XNU_TREE" ]; then
  echo "!! 源码树与本地不一致，仍继续，但补丁可能失败" >&2
fi

# 设备仓库里那份 build-xnu-4k-baseline.sh 是旧分支（硬写 arm64、没有 owner 头生成），
# 而 tree 步骤是用设备仓库的 scripts/ 覆盖上游的，所以先把上游（较新、带 owner 头
# 与 UNIXNU_XNU_ARCH）那份盖过去。
say "3.5/6 用上游脚本替换设备仓库里的旧副本"
cp -f "$ROOT/unixnu/scripts/build-xnu-4k-baseline.sh" \
      "$ROOT/unixnu-miro/scripts/build-xnu-4k-baseline.sh"

# 上游那份只认识别家的归档名（sheng-ufs / sheng-platform-power），miro 这边叫
# miro-ufs / miro-platform-power，另外还多一个 miro-boot-log 的 force_load。
# 抄完立刻就地改，否则最终链接会缺 native_ufs_* 与 sheng_pmgr_run。
say "3.6/6 把链接归档名改成 miro 的"
ROOT="$ROOT" python3 - <<'PY'
import os, pathlib
root = pathlib.Path(os.environ['ROOT'])
p = root / 'unixnu-miro/scripts/build-xnu-4k-baseline.sh'
t = p.read_text()
subs = [
    ('UFS_ARCHIVE=$ROOT/build/sheng-ufs/libShengUfs.a',
     'UFS_ARCHIVE=${XNU_NATIVE_UFS_ARCHIVE:-$ROOT/build/miro-ufs/libMiroUfs.a}'),
    ('PMGR_ARCHIVE=$ROOT/build/sheng-platform-power/libShengPlatformPower.a',
     'PMGR_ARCHIVE=${XNU_PMGR_ARCHIVE:-$ROOT/build/miro-platform-power/libMiroPlatformPower.a}'),
    ('"$SHENG_PMGR" "$ROOT/build/sheng-platform-power/libShengPlatformPower.a"',
     '"$SHENG_PMGR" "$ROOT/build/miro-platform-power/libMiroPlatformPower.a"'),
    # 2026-12-27 26L bring-up: MiroUfs has no signed owner root policy (NATIVE_VERIFIED_BLOCK is
    # off in this native-only image). Relax the owner-cache gate to a warning so the pre-existing
    # offline SystemOS union mount can be compiled and tested on the phone.
    ("""if [ "$OWNER_CACHE_MOUNT" = 1 ] && [ "$OWNER_ROOT_TRUST" != 1 ]; then
  echo 'The offline SystemOS mount requires real independent owner root enforcement' >&2
  exit 1
fi""",
     """if [ "$OWNER_CACHE_MOUNT" = 1 ] && [ "$OWNER_ROOT_TRUST" != 1 ]; then
  echo 'warning: 26L offline SystemOS mount without owner root trust (miro bring-up)' >&2
fi"""),
]
for old, new in subs:
    if old not in t:
        raise SystemExit('retarget anchor missing: ' + old[:60])
    t = t.replace(old, new)
anchor = '  KERNEL_EXTRA_ARCHIVES="$KERNEL_EXTRA_ARCHIVES ${XNU_EXTRA_LD_ARCHIVES:-}"'
extra = '''  if [ "${XNU_STORAGE_FAMILY:-1}" = 1 ]; then
    STORAGE_FAMILY_ARCHIVE=$ROOT/build/storage-family/libIOStorageFamily.a
    test -f "$STORAGE_FAMILY_ARCHIVE"
    KERNEL_EXTRA_ARCHIVES="$KERNEL_EXTRA_ARCHIVES -Wl,-force_load,$STORAGE_FAMILY_ARCHIVE"
    KERNEL_ARCHIVE_DEPENDENCIES="$KERNEL_ARCHIVE_DEPENDENCIES $STORAGE_FAMILY_ARCHIVE"
  fi
  if [ -n "${XNU_MIRO_STUB_ARCHIVE:-}" ]; then
    KERNEL_EXTRA_ARCHIVES="$KERNEL_EXTRA_ARCHIVES $XNU_MIRO_STUB_ARCHIVE"
    KERNEL_ARCHIVE_DEPENDENCIES="$KERNEL_ARCHIVE_DEPENDENCIES $XNU_MIRO_STUB_ARCHIVE"
  fi
  if [ "${XNU_MIRO_BOOT_LOG:-0}" = 1 ]; then
    MIRO_BOOT_LOG_ARCHIVE=$ROOT/build/miro-boot-log/libMiroBootLog.a
    test -f "$MIRO_BOOT_LOG_ARCHIVE"
    KERNEL_EXTRA_ARCHIVES="$KERNEL_EXTRA_ARCHIVES -Wl,-force_load,$MIRO_BOOT_LOG_ARCHIVE"
    KERNEL_ARCHIVE_DEPENDENCIES="$KERNEL_ARCHIVE_DEPENDENCIES $MIRO_BOOT_LOG_ARCHIVE"
  fi
'''
if anchor not in t:
    raise SystemExit('boot-log anchor missing')
t = t.replace(anchor, extra + anchor, 1)
boot_anchor = 'EXTRA_CFLAGS="$EXTRA_CFLAGS -DXNU_BOOT_PROGRESS=$BOOT_PROGRESS"'
boot_add = boot_anchor + '''
# XNU_BOOTSTRAP_STUB_LINK: 首过链接也必须拿到桩归档，否则 native_ufs_*/miro_* 未定义，
# 内核链接失败 → 头文件装不上 → 驱动会误判「还是首过」，永远进不到带归档的正式链接。
if [ "$BOOTSTRAP" = 1 ] && [ -n "${XNU_MIRO_STUB_ARCHIVE:-}" ]; then
  EXTRA_MAKE_ARGS+=("LD_KERNEL_ARCHIVES=${XNU_MIRO_STUB_ARCHIVE} -L${KERNEL_SDKROOT}/usr/local/lib/kernel -lfirehose_kernel")
fi'''
if boot_anchor not in t:
    raise SystemExit('boot anchor missing')
t = t.replace(boot_anchor, boot_add, 1)
p.write_text(t)
print('retargeted', p)
PY

# 构建脚本里钉死的 XNU_COMMIT 换成这次实际生成的提交号
for f in "$ROOT/unixnu/scripts/build-xnu-4k-baseline.sh" \
         "$ROOT/unixnu-miro/scripts/build-xnu-4k-baseline.sh"; do
  [ -f "$f" ] && perl -pi -e "s/$XNU_LOCAL_SHA/$XNU_HEAD/g; s/\\\$\{UNIXNU_XNU_ARCH:-arm64\}/\${UNIXNU_XNU_ARCH:-arm64e}/" "$f"
done

# iOS 26 的内核是 arm64e：pauth 指令要用上，否则 osfmk/kern/debug.c 报
# "this target does not support pointer authentication"。
export UNIXNU_XNU_ARCH=arm64e
# owner 启动清单要的卷 UUID（取自 ipados-26.5.2-23F84 的 [root]）
# 2026-12-27 26L: the flashed iOS image is iPadOS 26.6.2 (23G90): OS volume UUID is
# F7D783DC-... and the SystemCryptex volume UUID is 87EDFB6C-... (systemos.dmg superblock).
export XNU_OWNER_ROOT_VOLUME_UUID="F7D783DC-C2F6-456B-B0D4-89E99E5B1EF0"
export XNU_OWNER_CACHE_VOLUME_UUID="87EDFB6C-DF3C-45CA-9407-690746096535"

# local.toml：只覆盖我们自己携带的两棵树，其余按 profile 的 pin 去取
# CI 上拿不到原始 kernelcache，storage-kext-bindings 这一步必然失败；
# 首启里程碑先跳过它（代价：MiroUfs 用 build-storage-classes 编进的基类，运行期可能重复 OSMetaClass）。
python3 - "$ROOT/unixnu-miro/board.toml" <<'PYEOF'
import sys, pathlib
p = pathlib.Path(sys.argv[1])
skip = ('build-storage-kext-bindings.py', 'build-miro-touch-probe.py', 'build-miro-display-probe.py')
lines = [l for l in p.read_text().splitlines(True) if not any(k in l for k in skip)]
p.write_text(''.join(lines))
print('board.toml: storage-kext-bindings skipped')
PYEOF

cat > "$ROOT/unixnu-miro/local.toml" <<EOF
[[source]]
name = "sm8750"
kind = "soc"
local = "$ROOT/unixnu-sm8750-26"

[[source]]
name = "xnu"
kind = "refer"
local = "$XNU_DIR"
EOF

# ---------------------------------------------------------------- 3.7/6 26M 显示 M1
# 26M 只在 26L 安全基线之上加 MiroFramebuffer 归档、BootLog 与 ArmDTPlatform 弱挂接。
# apply 必须在 baseline step 3.6 重靶和 local.toml 之后运行；幂等，可重复执行。
say "3.7/6 应用 26M 显示 M1 overlay"
APPLY_26M="${KIT}/ci-26M-接线包/apply-26m-overlay.py"
test -f "$APPLY_26M"
python3 "$APPLY_26M" --board "$ROOT/unixnu-miro"

# ---------------------------------------------------------------- 3. 构建
say "6/6 构建内核（${OS_VER}，-j${JOBS}）"
cd "$ROOT/unixnu"
# 每次全新装配目标树：out/ 里那份 tree/.cache 一旦是旧的，device 新补丁就进不了构建
say "3.55/6 清空 out（强制重装目标树）"
rm -rf "$ROOT/unixnu/out"
# 首启里程碑不编 touch/display 探针归档，对应开关一并关掉，免得链接阶段找 libMiroTouch.a / libMiroDisplay.a
python3 - "$ROOT/unixnu-miro/configs/miro_defconfig" <<'PYEOF'
import sys, pathlib
p = pathlib.Path(sys.argv[1])
keys = ('CONFIG_XNU_MIRO_TOUCH=', 'CONFIG_XNU_MIRO_TOUCH_ARCHIVE=', 'CONFIG_XNU_MIRO_DISPLAY=', 'CONFIG_XNU_MIRO_DISPLAY_ARCHIVE=')
lines = [l for l in p.read_text().splitlines(True) if not l.startswith(keys)]
p.write_text(''.join(lines))
print('defconfig: touch/display probes off')
PYEOF

./unixnu defconfig miro_defconfig -D "$ROOT/unixnu-miro" --os "${OS_VER}"
./unixnu status --os "${OS_VER}" --json 2>/dev/null | python3 -c "import json,sys; d=json.load(sys.stdin); b=d['board']; print('arch =', b.get('arch')); print('root =', b.get('root'))" || true
echo "-- 目标树里的 device series："
find "$ROOT/unixnu/out" -path '*miro/tree/patches/xnu/series' -exec sh -c 'echo "  $1"; tail -3 "$1"' _ {} \; 2>/dev/null || true

# 首启是纯 RAM 引导：没有 Data seed，也没有签名过的 owner root，所以 owner 那几个
# 需要“真 root 校验”的开关必须先关掉，否则构建脚本直接拒绝：
#   The offline SystemOS mount requires real independent owner root enforcement
CFG=$(find "$ROOT/unixnu/out" -name .config -print | head -1)
echo "config = $CFG"
if [ -n "$CFG" ]; then
  # 2026-12-27 26L: enable the offline SystemOS/SystemCryptex union mount at "/" so
  # /System/Library/Caches/com.apple.dyld/dyld_shared_cache_arm64e becomes visible to dyld.
  # Keep DATA_MOUNT / BOOT_MANIFEST / CRYPTEX_FILES off for this bring-up step.
  python3 - "$CFG" <<'PYCFG'
import pathlib, re, sys
p = pathlib.Path(sys.argv[1])
t = p.read_text()
def set_flag(text, key, enabled):
    pat = re.compile(r'^(?:# )?' + re.escape(key) + r'(?:=.*| is not set)$', re.M)
    line = (key + '=y') if enabled else ('# ' + key + ' is not set')
    if pat.search(text):
        return pat.sub(lambda _m: line, text, count=1)
    return text.rstrip('\n') + '\n' + line + '\n'
for key, enabled in (
    ('CONFIG_XNU_OWNER_CACHE_MOUNT', True),
    ('CONFIG_XNU_OWNER_CACHE_STARTUP', True),
    ('CONFIG_XNU_OWNER_UNION_SYSTEMOS', True),
    ('CONFIG_XNU_OWNER_BOOT_MANIFEST', False),
    ('CONFIG_XNU_OWNER_DATA_MOUNT', False),
    ('CONFIG_XNU_OWNER_CRYPTEX_FILES', False),
):
    t = set_flag(t, key, enabled)
if 'CONFIG_XNU_OWNER_CACHE_VOLUME_UUID=' in t:
    t = re.sub(r'^CONFIG_XNU_OWNER_CACHE_VOLUME_UUID=.*$',
               'CONFIG_XNU_OWNER_CACHE_VOLUME_UUID="87EDFB6C-DF3C-45CA-9407-690746096535"',
               t, count=1, flags=re.M)
p.write_text(t)
print('26L owner config:', {k: re.search(r'^(?:# )?' + re.escape(k) + r'.*$', t, re.M).group(0)
      for k in ('CONFIG_XNU_OWNER_CACHE_MOUNT','CONFIG_XNU_OWNER_CACHE_STARTUP','CONFIG_XNU_OWNER_UNION_SYSTEMOS','CONFIG_XNU_OWNER_BOOT_MANIFEST','CONFIG_XNU_OWNER_DATA_MOUNT','CONFIG_XNU_OWNER_CRYPTEX_FILES')})
PYCFG
  grep -n "XNU_OWNER" "$CFG" || true
  # 2026-12-25: 关掉 SoftwareAES（NativeAES）与依赖它的 NativeRamBlock。
  # QEMU 实测（esp26s + run 51759199563 内核）：postModLoad 的超类链深度遍历崩在
  # NativeAES::gMetaClass 的 superClassLink = 0xfffffff006ae52d0 —— 那是
  # IOAESAccelerator::gMetaClass 的绝对符号（nm 里 A 型、共 22 个 IOAESAccelerator 符号），
  # prelink 为空（__PRELINK_TEXT/__PRELINK_INFO size 0）时这个地址没有映射。
  # 上游同款（UniXNU 设备记录 enchilada / r11）：native-only 镜像不能带 prelink-only 的
  # SoftwareAES 适配器 + 原始 kernelcache 地址绑定；build-xnu-4k-baseline.sh 在
  # XNU_NATIVE_AES=0 时不再 -force_load libSoftwareAES.a，原生类就不会进内核。
  # RamBlock 在构建脚本里硬要求 XNU_NATIVE_AES=1（"NativeRamBlock requires the qualified
  # original storage/AES prelink closure"），所以一并关；build-miro-ram-block.py 照跑但不进链接。
  perl -pi -e 's/^CONFIG_XNU_NATIVE_AES=y/CONFIG_XNU_NATIVE_AES=n/; s/^CONFIG_XNU_NATIVE_RAM_BLOCK=y/CONFIG_XNU_NATIVE_RAM_BLOCK=n/' "$CFG"
  # 2026-12-25 (QEMU 第二轮): native-only（--skip-prelink、prelink 为空）还要把 crypto bootstrap 从 prelinked 改 source。
  # prelinked 模式会让 build-xnu-4k-baseline.sh 给 prng_random.o 加 -UXNU_SOURCE_CORECRYPTO14，
  # 关掉 prng_random.c 里的 source_corecrypto14_bootstrap（STARTUP(SYSCTL, RANK_LAST)）；
  # 该模式假定原始 kernelcache 里的 com.apple.kec.corecrypto 会被 OSKext 正常拉起，但本镜像没有 prelink，
  # 结果 g_crypto_funcs 一直是 NULL，PE_init_iokit→IOPlatformExpertDevice::generatePlatformUUID
  # →sha1_init 在 [g_crypto_funcs+0x28] 处 data abort（FAR=0x28，ESR 0x96000005）。
  # 改成 source 后 prng_random.o 带 -DXNU_SOURCE_CORECRYPTO14=1，启动时 source_corecrypto14_bootstrap
  # 调用 namespaced corecrypto 的 corecrypto_kext_start → register_crypto_functions 注册 g_crypto_funcs；
  # 链接后 build-xnu-4k-baseline.sh / payload.py 会跑 seal-source-crypto-kernel.py 重签 HMAC。
  # 上游先例：unixnu docs/.vitepress/device-records/vermeer-qusno1.toml 第 163 行（native-only 必需 source）；
  # raphael-aruvelut-123.toml 第 27 行（prelinked 的 native-only 镜像没有任何 crypto 回调/provider）。
  perl -pi -e 's/^CONFIG_XNU_CRYPTO_BOOTSTRAP="prelinked"/CONFIG_XNU_CRYPTO_BOOTSTRAP="source"/' "$CFG"
  grep -n "CRYPTO_BOOTSTRAP" "$CFG" || true
  grep -n "NATIVE_AES\|NATIVE_RAM_BLOCK" "$CFG" || true
  grep -n "CRYPTO_BOOTSTRAP\|NATIVE_AES\|SOURCE_CORECRYPTO14" "$CFG" || true
fi
# 3.65/6 桩归档：把 26 上只剩“绝对地址绑定/历史符号”的几处补成可链接的桩。
# 这些符号本来在 17 上靠 prelink 闭包，26 上会造成 ld 的 writeAtoms 地址冲突断言。
say "3.65/6 生成桩归档"
STUB_DIR="$ROOT/build/miro-stubs"
mkdir -p "$STUB_DIR"
cat > "$STUB_DIR/miro_stubs.c" <<'STUBEOF'
typedef struct kmod_info kmod_info_t;
typedef struct OSMetaClass OSMetaClass;
/* darwin13: source crypto mode — prng_random.o now defines source_corecrypto14_original
   and source_corecrypto14_start_once (XNU_SOURCE_CORECRYPTO14, CRYPTO_BOOTSTRAP=source),
   so the stub must not define them again (duplicate symbols in one object). */
/* darwin26 链接缺口的弱桩：真实现分别在 libMiroBootLog.a / libMiroUfs.a /
   corecrypto14 源码归档里，靠 force_load 才进来。内核链接阶段（--skip-prelink）
   这些归档还没生成，所以先给弱定义占位；强定义一旦进链接就会覆盖弱桩。 */
__attribute__((weak)) int miro_kprintf_redirect(void) { return 0; }
__attribute__((weak)) void miro_panic_preprint(void *a, void *b) { (void)a; (void)b; }
__attribute__((weak)) int native_ufs_autoreset_poll(void *a) { (void)a; return 0; }
__attribute__((weak)) int native_ufs_log_sync(void) { return -1; }
__attribute__((weak)) int native_ufs_log_write(unsigned long long a, unsigned b, const void *c) { (void)a; (void)b; (void)c; return -1; }
__attribute__((weak)) int native_ufs_oops_log_write(void *a, unsigned b, const void *c, unsigned d) { (void)a; (void)b; (void)c; (void)d; return -1; }
__attribute__((weak)) void *source_corecrypto14_original(void) { return 0; }
__attribute__((weak)) int source_corecrypto14_start_once(void) { return 0; }
/* bootstrap 首过链接时 libfirehose_kernel 与 libMiroBootLog 还没进链接，先给弱定义。 */
__attribute__((weak)) void *__firehose_buffer_create(void *a, unsigned b, unsigned c, void *d) { (void)a;(void)b;(void)c;(void)d; return 0; }
__attribute__((weak)) int __firehose_buffer_tracepoint_flush(void *a, void *b) { (void)a;(void)b; return 0; }
__attribute__((weak)) int __firehose_buffer_tracepoint_reserve(void *a, unsigned b, void **c, void **d) { (void)a;(void)b;(void)c;(void)d; return 0; }
__attribute__((weak)) int __firehose_kernel_configuration_valid(void) { return 0; }
__attribute__((weak)) int __firehose_merge_updates(void *a, unsigned b) { (void)a;(void)b; return 0; }
__attribute__((weak)) void miro_touch_probe(void) { }
__attribute__((weak)) void miro_display_probe(void) { }
__attribute__((weak)) void miro_fb_init(void) { }
__attribute__((weak)) int miro_fb_putc(int c) { (void)c; return 0; }
int sheng_pmgr_run(void) { return 0; }
void *sheng_original_pmgr_nub_create(void) { return 0; }
int sheng_original_pmgr_nub_read(void *a, void *b, void *c, void *d) { (void)a; (void)b; (void)c; (void)d; return -1; }
int sheng_original_pmgr_nub_write(void *a, void *b, void *c, void *d) { (void)a; (void)b; (void)c; (void)d; return -1; }
/* 2026-12-25: 关掉 NativeRamBlock（NATIVE_AES=0 连带）后，BootLog.c 顶部以 weak_import 声明的
   6 个 persist 计数变量没有强定义了，ld64 静态链接仍报 Undefined symbols（_boot_log_writer_impl
   引用）。按 BootLog.c 的 extern 类型（volatile uint64_t）补弱定义，初值 0（RamBlock 未跑时的值）。 */
__attribute__((weak)) volatile unsigned long long native_data_persist_state = 0;
__attribute__((weak)) volatile unsigned long long native_data_persist_pages = 0;
__attribute__((weak)) volatile unsigned long long native_data_persist_loaded = 0;
__attribute__((weak)) volatile unsigned long long native_data_persist_writes = 0;
__attribute__((weak)) volatile unsigned long long native_data_persist_errors = 0;
__attribute__((weak)) volatile unsigned long long native_data_persist_first_lba = 0;
STUBEOF
xcrun --sdk iphoneos clang -target arm64e-apple-ios26.0 -O2 -c -o "$STUB_DIR/miro_stubs.o" "$STUB_DIR/miro_stubs.c"
xcrun libtool -static -o "$STUB_DIR/libMiroStubs.a" "$STUB_DIR/miro_stubs.o"
export XNU_MIRO_STUB_ARCHIVE="$STUB_DIR/libMiroStubs.a"
export XNU_PMGR_ARCHIVE="$STUB_DIR/libMiroStubs.a"
ls -l "$STUB_DIR/libMiroStubs.a"

# 屏幕文本控制台（package/BootLog.c 里的 miro_fb_init/miro_fb_putc）在 libMiroBootLog.a 里，
# 只有把这个开关打开，基线脚本才会 force_load 它；否则 arm_vm_init / printf 会缺符号。
export XNU_MIRO_BOOT_LOG=1
# darwin26 的 printf/debug 直接引用 MiroUfs 的日志钩子（native_ufs_*）。
# 必须把 MiroUfs 归档 force_load 进来，否则最终链接报这 4 个符号未定义。
export XNU_NATIVE_UFS=1
# 2026-12-26: APFS fileset native 必须带 LC_DYLD_CHAINED_FIXUPS + LC_SEGMENT_SPLIT_INFO，
# 才能被 XnuPrelink fileset_emit 消费（MakeInc.def 在 XNU_KERNEL_CHAINED_FIXUPS=1 时加
# -add_split_seg_info -kernel）。仅影响 native 构建；reference 构建在 3.99 显式 env -u。
export XNU_KERNEL_CHAINED_FIXUPS=1

echo "   clang: $(clang --version | head -1)"
echo "   xcode: $(xcodebuild -version 2>/dev/null | head -2 | tr '\n' ' ')"
cd "$ROOT/unixnu"
# 让补丁必定重新落地：清掉上次缓存下来的已准备 xnu 工作树（它会被按 feeds 重建并重放 series）
say "3.7/6 清掉 xnu-work 缓存，强制重放补丁序列"
find "$ROOT/unixnu/out" -type d -name xnu-work -prune -print -exec rm -rf {} + 2>/dev/null || true
echo "series:"; cat "$ROOT/unixnu-miro/patches/xnu/series"
set +e
./unixnu build kernel --os "$OS_VER" -D "$ROOT/unixnu-miro" -j "$JOBS" --skip-prelink \
  --local-module "refer:xnu=$XNU_DIR" \
  --local-module "soc:sm8750=$ROOT/unixnu-sm8750-26" 2>&1 | tee "$ROOT/build-$OS_VER.log"
RC=${PIPESTATUS[0]}
set -e
echo "exit=$RC"

# ---------------------------------------------------------------- 3.9 补丁落地核查
say "3.9/6 核查 10-entry-proof 是否真的落到源码里"
set +e
for f in $(find "$ROOT" -name start.s -path '*arm64*' 2>/dev/null | head -10); do
  echo "-- $f  row_r=$(grep -c miro_g_row_r "$f")  exc=$(grep -c miro_exc_handler "$f")  size=$(wc -c < "$f")"
done
echo "-- 内核里是否含 0xFC800000 的 MOV64 序列："
python3 - "$ROOT" <<'PY'
import glob, struct, sys
root = sys.argv[1]
def le(v): return struct.pack("<I", v)
def movk(rd, imm, hw): return le(0xF2800000 | (hw << 21) | ((imm & 0xffff) << 5) | rd)
pat = movk(10,0,3)+movk(10,0,2)+movk(10,0xFC80,1)+movk(10,0,0)
for k in glob.glob(root + "/unixnu/out/**/mach.development*", recursive=True):
    if k.endswith(('.dSYM','.exp','.a')) or 'unstripped' in k:
        continue
    try:
        d = open(k, 'rb').read()
    except OSError:
        continue
    print("   kernel", k, len(d), "entry-proof hits =", d.count(pat))
PY
set -e

# ---------------------------------------------------------------- 3.95 存储类诊断
say "3.95/6 存储类与 prelink 诊断"
for k in $(find "$ROOT/unixnu/out" -type f -name 'mach.*' -size +1M | head -3); do
  echo "-- $k"
  echo "    IOStorageFamily 标识数: $(strings -a "$k" | grep -c 'com.apple.iokit.IOStorageFamily')"
  echo "    IOBlockStorageDevice 符号数: $(nm -a "$k" 2>/dev/null | grep -c 'IOBlockStorageDevice')"
  echo "    UniXNUBlockStorageDevice 字符串: $(strings -a "$k" | grep -c 'UniXNUBlockStorageDevice')"
  otool -l "$k" 2>/dev/null | grep -A4 '__PRELINK_INFO' | head -6
done
echo "-- libIOStorageFamily.a 成员:"
ar -t "$ROOT/build/storage-family/libIOStorageFamily.a" 2>/dev/null | head -14 || true

# 2026-12-27: 开发内核构建失败时立即收集 ctx.logs 并退出，避免继续跑约 11 分钟的 RELEASE reference
if [ "${RC:-1}" != 0 ]; then
  say "3.97/6 开发内核构建失败 rc=$RC，收集归档日志并停止"
  mkdir -p "$ROOT/artifacts"
  find "$ROOT/unixnu/out" -type f -path '*/miro/logs/*.log' -exec cp -v {} "$ROOT/artifacts/" \; || true
  exit "$RC"
fi

# ---------------------------------------------------------------- 3.98 POST HMAC 封签
# source crypto 模式（CONFIG_XNU_CRYPTO_BOOTSTRAP=source）下，corecrypto kext 启动时会跑
# FIPS POST 自检，其中 fipspost_post_integrity 比对 __TEXT_EXEC,__text 的 HMAC 与 __fips_hmacs
# 字段；不封签直接启动会在 "FIPS Kernel POST Failed (-2074)" 处 panic（QEMU 实测）。
# 这里在产物收集前按源码模式约定补签：seal 脚本同时把 static_if 测试跳转位预写成最终态。
say "3.98/6 source-crypto POST HMAC 封签"
if [ "${RC:-1}" = 0 ]; then
  KM=$(find "$ROOT/unixnu/out" -type f -name 'kernel.macho' | head -1)
  if [ -n "$KM" ]; then
    TREE=$(dirname "$(dirname "$KM")")/tree
    echo "-- seal $KM"
    ( cd "$TREE" && UNIXNU_XNU_ARCH=arm64e UNIXNU_IOS_VERSION="26.0" python3 scripts/seal-source-crypto-kernel.py "$KM" )
    ls -l "$KM" "$KM.crypto-hmac.json" 2>/dev/null || true
    cat "$KM.crypto-hmac.json" 2>/dev/null || true
  else
    echo "WARN: kernel.macho not found, skip seal"
  fi
fi

# ---------------------------------------------------------------- 3.99 RELEASE 参考内核
# p44 APFS prelink 的 donor 是 Apple RELEASE（LTO）kernelcache；
# 用带符号的同源 RELEASE 内核做 --fileset-reference，让 matcher 靠唯一代码匹配
# 把 donor 函数名传回 native 符号表（见 kits/XnuPrelink/README.md）。
if [ "${BUILD_REF:-1}" = 1 ]; then  # 2026-12-26: 默认同时产 RELEASE reference
  say "3.99/6 构建带符号 RELEASE 参考内核（--lto）"
  TREE=$(find "$ROOT/unixnu/out" -type d -path '*/miro/tree' -print -quit)
  echo "reference tree: $TREE"
  test -n "$TREE"
  mkdir -p "$ROOT/artifacts"
  # 2026-12-26: reference 内核不链接 MiroBootLog，板级补丁里的 4 个显示/日志钩子未定义；
  # 让 build-fileset-release-reference.py 的 native-stubs 正则把它们一起补成桩。
  python3 - "$TREE/scripts/build-fileset-release-reference.py" <<'PYREF'
import sys
from pathlib import Path
p = Path(sys.argv[1]); s = p.read_text()
old = 'native_[a-z0-9_]+|boot_log_[a-z0-9_]+|boot_cache_input_capture'
new = old + '|miro_fb_init|miro_fb_putc|miro_kprintf_redirect|miro_panic_preprint|miro_framebuffer_start'
if new not in s:
    assert old in s, 'reference stub regex anchor missing'
    p.write_text(s.replace(old, new, 1))
print('patched reference stub regex')
PYREF
  set +e
  (
    cd "$TREE"
    env -u XNU_KERNEL_CHAINED_FIXUPS UNIXNU_IOS_VERSION=26.0 UNIXNU_XNU_DARWIN=25.5.0 UNIXNU_XNU_VERSION=12377.121.6       python3 scripts/build-fileset-release-reference.py --tree "$TREE" --lto
  )
  REF_RC=$?
  set -e
  for lg in "$TREE"/build/xnu/fileset-reference/lto-*/lto-build.log; do
    [ -f "$lg" ] || continue
    cp "$lg" "$ROOT/artifacts/ref-lto-build.log"
    echo "--- $lg (last 120 lines) ---"
    tail -120 "$lg"
  done
  ls -l "$TREE/build/xnu/fileset-reference/" || true
  if [ "$REF_RC" != 0 ]; then
    echo "REFERENCE FAILED rc=$REF_RC"
    exit "$REF_RC"
  fi
fi

# ---------------------------------------------------------------- 4. 收产物
say "收集产物"
mkdir -p "$ROOT/artifacts"
find "$ROOT/unixnu/out" -type f \( -name 'mach.*' -o -name 'kernel.macho*' \) -size +1M \
  -exec cp -v {} "$ROOT/artifacts/" \; || true
# 完整构建日志（GitHub 会把超长步骤输出掐掉，只有这份是全的）
find "$ROOT/unixnu/out" -type f -name '*.log' \
  -exec sh -c 'cp -v "$1" "$2/$(basename $(dirname $(dirname "$1")))-$(basename "$1")"' _ {} "$ROOT/artifacts" \; || true
ls -l "$ROOT/artifacts" || true
exit "$RC"