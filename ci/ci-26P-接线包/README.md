# 26P CI overlay kit (candidate)

Delta on top of the 26O-patched UniXNU-miro tree for the 26O real-device stop:
`owner cache stage 3 mount /dev/disk0s1 -> ENOENT (2)` after `NativeUfs: OS volume registered as disk3s1 (1,5)`.

Root cause targeted: SystemOS is started before `vfs_mountroot()`, so `exposeVolume()` attached
`IOMediaBSDClient` and set `BSD Name/Major/Minor` on the volume IOMedia before `/dev` was mounted.
The resulting `/dev/disk0s1` node was not live when `load_init_program()` mounted SystemOS.

Changes (`patch/miro-ufs-defer-devfs-node.patch`, applied after `ci-26O-接线包`):
- `exposeVolume()` waits for `/dev/null` to resolve (root vnode present + devfs mounted) before
  creating `IOMediaBSDClient`; it then verifies `/dev/<BSD Name>` exists and `vnode_specrdev`
  equals `makedev(Major, Minor)`.
- failed clients are detached/released and stale `BSD *` properties removed; a live client is
  kept under a per-window `exposeLock` instead of leaking one client per 100 ms tick.
- `native_verified_block_volume_device()` exposes pending windows on each attempt and retries
  the UUID/size IOMedia match for up to 10 s (load_init_program runs after /dev is mounted).
- `cacheMediaCandidate()` requires a live `/dev/<name>` node matching Major/Minor; removed the
  major/minor fallback that let stage 1 pass with no usable `/dev/disk0s1`.
- publication `wait()` no longer requires pre-`/dev` exposure (that requirement blocked
  SystemOS publication ordering / accepted stale properties); the BSD node is created once
  `/dev` exists.

Usage on CI: directory sits next to `ci-26O-接线包/`; `ci/build-26P.sh` calls it at 3.8/6 after
the 26O overlay. `ci/build-26.sh` hands off to `build-26P.sh` when present.
