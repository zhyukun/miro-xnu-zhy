# MiroFramebuffer（M1 显示服务移植）

`drivers/MiroFramebuffer/` 是从 K90（`annibale`）显示快照 `879298d` 移植到 miro 26 原生内核的
`IOSurface` + `IOMobileFramebuffer` 服务实现。目标是先让内核发布与 K90 同名的
`IOMobileFramebuffer` / `IOCoreSurfaceRoot` / `IOSurfaceRootUserClient` 等 IOService，
复用 `package/BootLog.c` 已映射的 UEFI/GOP 帧缓冲，为后续 M2/M3 的用户态显示器合成器提供入口。

> 旧的 `drivers/MiroDisplay/`（纯 C 参考、`MiroDisplayProbe.c`、`LegacyDisplayProbe.cpp`）仍保留作历史资产，
> 不再往内核接线；M1 以本目录为准。57 号方案原文见
> `F:\000iOSOnRK80P\07-我们的工作区\57-K90显示路径研究与miro显示服务落地方案.md`。

## 1. 文件构成

- 从 K90 显示快照拷入并适配的 23 个文件：
  - `MiniIOSurface.cpp/.h`、`MiniIOSurfaceABI.h/.inc`、
    `MiniIOSurfaceStats/Notifier/Probe/Values/UserClient/SharedEvent.inc`
  - `MiniIOMobileFramebuffer.cpp`
  - `MiniFramebufferSwap.h`、`MiniFramebufferScale.h`、`MiniFramebufferIsland.h`
  - `MiniFramebufferFlip/Pacing/Record/Rows/Yuv/UserClient/DCS/Dim/DpuScale.inc`
- 新建的 2 个板级文件：
  - `MiroDrivers.h`：板级标记、弱引用声明、`miro_*` 兼容声明。
  - `MiroFramebufferCompat.cpp`：K90→miro 的全部兼容层与启动入口。

## 2. 启动路径

```
ArmDTPlatform::configure()
  └─ registerService()
       └─ miro_framebuffer_start(this)              // ArmDTPlatform.cpp 中 weak_import，挂接点
            ├─ PE_parse_boot_argn("miro-fb", ...)   // 默认 1；miro-fb=0 整条链不启动
            ├─ MiniIOSurfaceStart(provider)         // 发布 IOSurfaceRoot 等
            └─ MiniIOMobileFramebufferStart(provider)
                 ├─ 从 BootLog 弱引用 miro_fb_kernel_info() 取已映射 VA/宽/高/stride
                 ├─ setName("disp0") → miro_fb_graphics_on() → registerService()
                 └─ publishDisplayNode(): /arm-io → 合成 /arm-io → /soc
```

关键点：

- `package/BootLog.c` 增加 `miro_fb_graphics_on()` 与 `miro_fb_kernel_info(frame,width,height,stride)`；
  图形模式开启后 `miro_fb_putc()` 不再画点阵，只把字符继续收进 `miro_ring` 日志环；panic 区段改用
  `miro_fb_putc_raw()`，仍可覆盖屏幕。
- `MiniIOMobileFramebuffer::start()` 不再做第三次 `ml_io_map`：优先取 BootLog 的 VA；失败才回退
  `vinfo` 并打印 `BootLog framebuffer unavailable, using vc_info`；仍无有效帧缓冲则打印
  `no usable boot framebuffer` 并返回 false。
- `MiniFramebufferDCS.inc` / `Dim.inc` / `DpuScale.inc` / `Flip.inc` 的 `gDcs`、`gDim`、`gDpuScale`、
  `gFlip`、`gFBIdleProbe` 全部是 `static const uint32_t ... = 0`，boot-arg 不能重新打开；
  `flip_start()` 因 `gFlip == 0` 在任何硬件映射前直接返回。首帧阶段只做服务注册与 CPU 侧 surfaces，
  不碰 miro MDSS/DCS/DSI/背光硬件。
- `MiniFramebufferRows.inc::islandMask()` 对 miro 一律清零掩码返回空掩码，启动日志为
  `island mask disabled for miro`；不套用 K90 的 1206×2622 / 挖孔参数。
- 默认逻辑尺寸 `1440x3200`、DPI `526`、`fb_threads=1`、`surftrace=8`、`fbtrace=3`。

## 3. 启动参数

| 参数 | 默认 | 作用 |
|---|---|---|
| `miro-fb=0` | 1（开启） | 关闭 `MiniIOSurface`/`MiniIOMobileFramebuffer` 启动，做 A/B 对照开机 |
| `fbtrace=N` | 3 | 记录每个 selector 的前 N 次调用 |
| `fb_threads=N` | 1 | 行缩放线程数（1–8），首帧保持单线程 |
| `surftrace=N` | 8 | 记录前 N 个 surface 的创建/销毁 |
| `surftrace_of=NAME` | 空 | 只跟踪名字以 NAME 开头的进程所建 surface |
| `fb_src_tl=N` | 0 | 保留 K90 源行跟踪开关（默认关） |
| `miro-log=1` | 由 26L board 携带 | BootLog 日志落盘（沿用现有配置） |

sysctl 节点：`kern.miro.*`（由 `MiroFramebufferCompat.cpp` 注册，原 `kern.annibale.*` 已全部改名）。

## 4. 本地构建

```bash
cd /home/zhyukun/k80pro/unixnu-miro
python3 scripts/build-miro-framebuffer.py
```

- 脚本自动查找 `OSIterator.cpo.json` 编译记录（优先板级 `build/xnu`，其次
  `~/k80pro/unixnu/out/miro/*/miro/tree/build/xnu`），复用其中 arm64e 参数与头路径。
- 产物：`build/miro-framebuffer/libMiroFramebuffer.a`（含 `MiniIOSurface.cpp.o`、
  `MiniIOMobileFramebuffer.cpp.o`、`MiroFramebufferCompat.cpp.o`）。
- 也可显式指定：`python3 scripts/build-miro-framebuffer.py --record <OSIterator.cpo.json> --out <目录>`。
- 依赖 `/opt/unixnu-linux/llvm/bin/clang-24`（由编译记录给出路径）和 `llvm-ar-18`（Darwin 归档格式）。

## 5. 一致性检查

```bash
python3 scripts/check-miro-framebuffer-guards.py            # 静态检查
python3 scripts/check-miro-framebuffer-guards.py --build    # 另重编译归档并核对符号
```

检查项包括：25 个源文件齐全；无遗留 `annibale_*` 引用；`gFlip/gDcs/gDim/gDpuScale/gFBIdleProbe`
仍为常量 0；`ArmDTPlatform.cpp` 对 `miro_framebuffer_start` 是弱引用且判空调用；`BootLog.c`
提供 `miro_fb_graphics_on`/`miro_fb_kernel_info` 强定义；`MiroFramebufferCompat.cpp` 提供
`miro_tl`、`loader_recording`、`loader_set_scanout_pa/mode`、`MiniIOSurfaceDrawn`、
`MiniIOSurfaceGPUStopped`、`MiniAppleARMBacklightFramebufferProperties`、`kern.miro` 节点；
归档内 9 个 OSMetaClass 无重复，`_miro_fb_graphics_on`/`_miro_fb_kernel_info` 仅为 weak import。

## 6. 判读行（真机 `fastboot boot` 后看屏/日志）

正常启动链应依次看到：

- `MiroFramebuffer: miro-fb=1, starting IOSurface then IOMobileFramebuffer on ...`
- `MiniIOSurface: ...`（surface 服务注册）
- `MiniIOMobileFramebuffer: island mask disabled for miro (...)`
- `MiniIOMobileFramebuffer: display 1440x3200 on a panel of 1440x3200 (5760 bytes per row)`
- `publishDisplayNode parent=<...> attach=1`（若 firmware DT 无 `/arm-io`，先看到
  `safety: no /arm-io; synthesizing under registry root` 再 attach）

失败判读：

- `MiroFramebuffer: miro-fb=0, IOSurface/IOMobileFramebuffer not started`：检查 boot args 是否误带 `miro-fb=0`。
- `MiniIOMobileFramebuffer: BootLog framebuffer unavailable, using vc_info ...`：BootLog 几何导出未被调用，
  回退到 vinfo；若尺寸为 0 则留意后面是否 `no usable boot framebuffer`。
- `MiniIOMobileFramebuffer: no usable boot framebuffer (...)`：BootLog 与 vinfo 都无有效帧缓冲，服务不会发布。
- `MiniIOMobileFramebuffer: no thread to put frames on the panel with`：线程创建失败。
- `safety: no /arm-io` 后仍无 `publishDisplayNode`：检查合成父节点/attach 日志。
- `MiniIOMobileFramebuffer: selector N not implemented`：用户态用到未移植 selector，记录 N 反馈。
- `MiniIOSurface` / `SwapEnd` 报 bad size：核对 `MiniFramebufferSwap.h` 0x46c/0x588 分支。

## 7. 当前边界

- 本目录是 M1：**服务注册 + CPU 帧缓冲几何共享**。真首帧（用户态合成器扫描输出）要等 26L 的
  SystemCryptex/dyld 共享缓存路径打通、用户态能起来之后，由 M2/M3 继续；当前 `gFlip=0` 不写硬件。
- 未在本轮完成：完整内核链接（26L 尚未启用 `CONFIG_XNU_MIRO_FRAMEBUFFER`）、CI 构建、QEMU 冒烟、
  真机测试。详见 `F:\000iOSOnRK80P\07-我们的工作区\61-显示M1离线移植-MiroFramebuffer.md`。
- 不修改分区/GPT/userdata，不自动重启，不切槽；真机只允许用户本人 `fastboot boot` 只读 RAM 启动。