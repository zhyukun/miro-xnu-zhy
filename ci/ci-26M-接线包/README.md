# 26M（显示 M1 / MiroFramebuffer）CI 接线包

用途：给下一次 macOS CI 构建 26M 镜像时，把本地已验证的 **MiroFramebuffer 归档 + BootLog + ArmDTPlatform 挂接 + 基线 force_load** 一次性接入。不触碰 26L 上机包，不修改手机分区，不自动触发 CI。

## 1. 包里有什么

- `overlay/drivers/MiroFramebuffer/`：26 个文件（23 个显示服务源 + `MiroDrivers.h` + `MiroFramebufferCompat.cpp` + `README.md`），来自 WSL `/home/zhyukun/k80pro/unixnu-miro/drivers/MiroFramebuffer/`。
- `overlay/package/BootLog.c`：当前本地已编译验证版本（图形模式门控、`miro_fb_kernel_info()` VA/几何导出、panic raw 输出；保留 `miro_log_tick`/触摸/显示探针弱挂接）。
- `overlay/drivers/ArmDTPlatform/ArmDTPlatform.cpp`：`registerService()` 后弱调用 `miro_framebuffer_start(this)` 的完整文件（子模块 `HEAD` 的 5 行 diff 同时见 `patch/armdtplatform.diff`）。
- `overlay/scripts/build-miro-framebuffer.py`：从 `OSIterator.cpo.json` 编译三单元并打 Darwin 格式静态库，优先 `/usr/bin/llvm-ar-18` → `llvm-ar` → `libtool -static`。
- `overlay/scripts/check-miro-framebuffer-guards.py`、`overlay/scripts/build-miro-touch-probe.py`：本地验证过的守卫和触摸探针脚本（26M 可不启用触摸探针，仅保持一致）。
- `apply-26m-overlay.py`：把 overlay 覆盖到 `$ROOT/unixnu-miro`，并在 `board.toml`、`configs/miro_defconfig`、已重靶的 `scripts/build-xnu-4k-baseline.sh` 补入 26M 接线。
- `build-26M.sh`：在现有 26L CI 脚本基础上已插入 3.7/6 hook 的完整版本，可直接作为 kit 的 `ci/build-26M.sh`（与 `build-26-next.sh` 同目录名约定）；已通过 `bash -n`。
- `check-26m-wiring.py`：离线预检脚本（真实 `unixnu` 的 `parse_config`/`xnu_env` 验证 `CONFIG_XNU_MIRO_FRAMEBUFFER`→`XNU_MIRO_FRAMEBUFFER=1`、`{tree}` 展开、hook 顺序与 overlay 哈希）；本地 17/17 通过。
- `patch/armdtplatform.diff`：子模块增量补丁，便于人工审阅，也可单独 `git -C drivers/ArmDTPlatform apply`。

## 2. CI 上怎么用

- 推荐：把本目录放到 `$KIT/ci-26M-接线包/`，并把 `build-26M.sh` 作为 `$KIT/ci/build-26M.sh` 使用（它已包含 apply 调用，无需再手工改 26L 脚本）。原 26L 脚本也可照下面手工加一行：

在现有 `build-26-next.sh`（macOS 上运行）中，**放在 baseline 已完成 step 3.6 重靶、且 `local.toml` 已写好之后、`cd "$ROOT/unixnu"` 构建之前**，加：

```bash
say "3.7/6 应用 26M 显示 M1 overlay"
APPLY_26M="$KIT/ci-26M-接线包/apply-26m-overlay.py"
test -f "$APPLY_26M"
python3 "$APPLY_26M" --board "$ROOT/unixnu-miro"
```

同时把 `ci-26M-接线包` 目录随 kit 一起上传/放到 `$KIT/ci-26M-接线包/`。

注意：**不要**把 `apply-26m-overlay.py` 放在 step 3.6 之前，否则 CI 脚本复制上游 `build-xnu-4k-baseline.sh` 时会覆盖掉刚插入的 `XNU_MIRO_FRAMEBUFFER` 分支。也**不要**修改 26L 脚本原有的 `board.toml`/`miro_defconfig` 清理块：它只清 `CONFIG_XNU_MIRO_TOUCH/DISPLAY`，不会清 `CONFIG_XNU_MIRO_FRAMEBUFFER`。

## 3. apply 脚本会做什么

1. 覆盖写入：
   - `$ROOT/unixnu-miro/drivers/MiroFramebuffer/`（26 文件）
   - `$ROOT/unixnu-miro/package/BootLog.c`
   - `$ROOT/unixnu-miro/drivers/ArmDTPlatform/ArmDTPlatform.cpp`
   - `$ROOT/unixnu-miro/scripts/build-miro-framebuffer.py`
   - `$ROOT/unixnu-miro/scripts/check-miro-framebuffer-guards.py`
   - `$ROOT/unixnu-miro/scripts/build-miro-touch-probe.py`
2. `board.toml` 的 `archives = [...]` 增加 `"build-miro-framebuffer.py"`（已存在则跳过）。
3. `configs/miro_defconfig` 追加：
   - `CONFIG_XNU_MIRO_FRAMEBUFFER=y`
   - `CONFIG_XNU_MIRO_FRAMEBUFFER_ARCHIVE="{tree}/build/miro-framebuffer/libMiroFramebuffer.a"`
4. 在 `scripts/build-xnu-4k-baseline.sh` 的 `KERNEL_EXTRA_ARCHIVES="$KERNEL_EXTRA_ARCHIVES ${XNU_EXTRA_LD_ARCHIVES:-}"` 之前插入 `XNU_MIRO_FRAMEBUFFER=1` 的 `force_load` 分支。

脚本是幂等的；在本地 `/tmp/mock26m` 模拟板树（用上游 baseline 副本）验证过分支插入，`apply` 输出 `baseline patched=True`。

## 4. CI 构建时序与验收

1. **bootstrap 首过**：UniXNU 驱动先做 `XNU_BOOTSTRAP=1`，留下 `build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/libkern/DEVELOPMENT/OSIterator.cpo.json`；随后 board archive 构建器才运行——这是 `build-miro-framebuffer.py` 能拿到编译记录的前提，不需要预置本地 out 树。
2. **归档构建**：日志应出现 `compile MiniIOSurface.cpp` / `MiniIOMobileFramebuffer.cpp` / `MiroFramebufferCompat.cpp`，产物 `build/miro-framebuffer/libMiroFramebuffer.a` 约 1.3 MB（本地 Linux clang-24 产物 1,315,944 B；macOS clang 数字可能不同）。
3. **链接**：最终链接日志应有 `libMiroFramebuffer.a` 的 `-force_load`；`MiroFramebufferCompat` 的 `_miro_fb_graphics_on`/`_miro_fb_kernel_info` 应由 `BootLog.o` 强定义。如果 macOS ld 对弱导入/OSMetaClass 报重复或 undefined，保留完整链接日志再按 61 号 §5.7 处理，不要静默删掉 archive。
4. **产物**：CI 收集 `kernel.macho`、日志与 RELEASE reference；在本地按既有流程灌 `darwin26M` 镜像并填 `boot/上机单-49-darwin26M-显示M1（待镜像）.md` 的 SHA256/大小。**本轮不触发 CI、不打镜像。**
5. **QEMU 冒烟**：用既有 esp26s 流程跑新内核；预期仍在 UFS/systemos 处停（与 26L 同类），但不应在 `miro_framebuffer_start`/`MiniIOSurfaceStart`/`MiniIOMobileFramebufferStart` 前或中途 panic；启动日志应出现 `MiroFramebuffer: miro-fb=1` 或 `miro-fb=0`，允许 `publishDisplayNode` 打印找不到父节点后回退，但不得死机。

## 5. 已知边界

- 本包只准备 CI 接线，**未修改本地 `board.toml`/`configs/miro_defconfig`**（本地仍保持 26L 状态，避免误触发），也未提交 git/推送。
- `check-miro-framebuffer-guards.py` 明确要求本地 defconfig 不出现 `CONFIG_XNU_MIRO_FRAMEBUFFER=y`；CI 应用 overlay 后不要在该树上直接跑这个守卫（它面向本地 26L 安全状态）。
- `overlay/scripts/build-miro-touch-probe.py` 依赖 `startup.o.json`；若 26M 不启用 `CONFIG_XNU_MIRO_TOUCH`，CI 原有清理块会把它关掉，不影响 framebuffer 构建。
- 任何真机写入/刷机/切槽仍由用户本人执行；真机仅 `fastboot boot`，不改手机 `/data/darwin/iOS.img`。