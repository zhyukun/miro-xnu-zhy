# miro XNU 基线构建仓库（待推送）

这个目录就是可以直接当 GitHub 仓库根目录用的成品。目的只有一个：**验证 xnu-12377.121.6 + dada 补丁能否在 arm64 宿主编出 arm64e 内核。**

## 目录结构

```
.github/workflows/build-kernel.yml      工作流（8 步）
patches/xnu-12377.121.6-dada.patch      3.3 MiB，来自 superboyyy/hakios-arm64e-dada
patches/xnu-12377.121.6-dodge.patch     49 KiB，来自 iola1999 方，默认不启用
```

## 怎么推

在 `repo-staging` 目录里执行（**不要用本机 git 走 443，本机 git 通道不通**；用 GitHub 网页上传，或走 `api.github.com` REST）：

1. 在 GitHub 网页建一个 **public** 仓库，名字建议 `miro-xnu-baseline`
2. 网页上传：把 `patches` 和 `.github` 两个目录整体拖进去
3. 首次 push 会自动触发 `build-kernel`，也可以在 Actions 页面点 `Run workflow`

选 public 的原因：macOS runner 在私有仓按 **10 倍**计费，2000 分钟额度只够约 5 次全量；public 仓免费不限。

## 这次跑要看的三个数

| 看什么 | 在哪 | 合格线 |
| --- | --- | --- |
| 宿主是不是 arm64 | `工具链盘点` 步骤 | `uname -m` = `arm64` |
| 六个工具在不在 | 同上 | `clang ld mig iig unifdef csh` 全部有路径，无 MISSING |
| SoC 符号在不在 | `产物校验` 步骤 | `_hakios_soc_device` / `_hakios_soc_facts` / `_hakios_soc_is_sm8750` 三个 present |

跑通了会在 Summary 里自动写出内核大小和 SHA-256，产物挂在 Artifacts `kernel-miro`。

## 预期

- 首次全量：25–40 分钟（`xnu-deps` 要现编）
- 缓存命中后：5–8 分钟
- 超时上限 120 分钟

## 注意

- `MACHINE=BCM2837` 是社区通用占位，产物文件名是 `mach.development.bcm2837`。不是笔误，别改。
- `-k` 参数必须留着。链接之后的报错都是无害的，去掉 `-k` 反而会构建失败。
- 补丁三选一：默认只打 dada；下拉选 `dodge` 才叠 dodge；将来我们自己的补丁命名成 `xnu-12377.121.6-miro.patch` 放 `patches/` 里，选 `miro` 即可。