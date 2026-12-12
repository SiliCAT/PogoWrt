# PogoWrt 分支性研究课题：/var 持久化与运行时目录分层

- 版本：v0.1（阶段性研究草稿）
- 日期：2026-12-09
- 状态：源码初审完成，未立项实施，未修改构建配置，未进行镜像构建或实机回归
- 研究基线：OpenWrt v25.12.0，固定提交 `4da53efc2fe744601e6189492dbd06b8930d72b8`；PogoPlug V4 / kirkwood/generic / ARMv5TE
- 本仓库研究底本：`bb48081f443dbedb7c38dcfe9b1758a733cf8330`
- 关联：[pogowrt-drbd 状态目录评估](https://github.com/SiliCAT/pogowrt-drbd/blob/main/docs/05-u02-state-directory-options.md)

## 1. 背景与研究边界

PogoWrt 正逐步承担服务器型存储业务。DRBD 等应用的 /var/lib 状态需要跨重启保留，而 OpenWrt 默认将整个 /var 指向 /tmp。研究目标并非强行取消 tmpfs，而是评估将需要持久化的应用状态从易失目录分离的原生能力、耦合范围和最外层实施位置。

本课题从 DRBD 主线派生，但不成为 DRBD 用户空间构建的前置条件。既定合同保持：DRBD 标准路径不变，持久状态由 PogoWrt 部署层提供，持久化未就绪时拒绝有状态操作。不修改 DRBD 源码，不在 APK 中引入挂载或自动启动逻辑。本草稿不代表已决定变更 PogoWrt 全局布局。

## 2. 实机调查基线

以下为 2026-12-09 用户提供的只读实机输出归纳，不是重新执行的测量。

| 项目 | 实际观察 |
|---|---|
| /var | 相对符号链接 tmp，解析为 /tmp |
| /var/lib | 调查时不存在；预期解析 /tmp/lib |
| /var/run、/var/lock | 实际解析 /tmp/run、/tmp/lock |
| /tmp | tmpfs，57.9 MiB，总使用 232 KiB |
| /overlay | /dev/dm-4，XFS rw，272.0 MiB，已用 26.8 MiB，可用 245.2 MiB |
| / | OverlayFS rw |
| /rom | /dev/loop0，SquashFS ro |
| /boot | /dev/mmcblk0p1，VFAT ro |
| /etc/config/fstab | 仅 local_swap，label SWAP，enabled=1 |

/overlay 是现有持久状态的候选载体，但尚未通过重启、根存储失效和升级行为验证，也尚未确认 dm-4 的全部底层依赖。tmpfs 的容量上限并非预分配的物理内存，不得将 57.9 MiB 算作取消 /var 后必然节省的 RAM。

## 3. 关键发现：上游已经原生支持

固定源码 [config/Config-images.in#L352-L357](https://github.com/openwrt/openwrt/blob/4da53efc2fe744601e6189492dbd06b8930d72b8/config/Config-images.in#L352-L357)：

```kconfig
config TARGET_ROOTFS_PERSIST_VAR
    bool "Make /var persistent"
    help
      Do not symlink /var to /tmp, so that its content will persist
      across reboots. When enabled, /var/run will still be linked
      to /tmp/run.
```

对应 [package/base-files/Makefile#L222-L228](https://github.com/openwrt/openwrt/blob/4da53efc2fe744601e6189492dbd06b8930d72b8/package/base-files/Makefile#L222-L228)：

```make
ifneq ($(CONFIG_TARGET_ROOTFS_PERSIST_VAR),y)
	rm -f $(1)/var
	$(LN) tmp $(1)/var
else
	mkdir -p $(1)/var
	$(LN) /tmp/run $(1)/var/run
endif
```

原生配置开关为 `CONFIG_TARGET_ROOTFS_PERSIST_VAR=y`。不需要内核补丁、C 源码补丁或新增守护进程。它改变 base-files 安装布局；不取消 /tmp 的 tmpfs，也不保证任意根存储一定持久。只有 /var/run 被该分支明确保留为易失目录。

| 路径 | 默认 | PERSIST_VAR=y（原生） |
|---|---|---|
| /var | -> tmp | 普通目录 |
| /var/run | /tmp/run | -> /tmp/run |
| /var/lib | /tmp/lib | 根文件系统中的目录（按业务创建） |
| /var/lock、/var/state | /tmp 下 | 根文件系统中的目录 |
| /var/log、/var/tmp | /tmp 下 | 根文件系统中的目录 |
| /tmp | tmpfs | tmpfs，不变 |

## 4. 耦合度与具体风险

### 4.1 基础启动和时序

[base-files 的 boot 脚本](https://github.com/openwrt/openwrt/blob/4da53efc2fe744601e6189492dbd06b8930d72b8/package/base-files/files/etc/init.d/boot#L22-L40) START=10，创建 /var/lock、log、run、state、tmp，建立 /run -> /var/run、/run/lock -> /var/lock。没有统一清理上一轮 /var/state 等内容。原生 /var/run 链接指向 /tmp/run 时，必须在实际启动中验证目标目录及 /run/lock 的创建时序，不能仅凭配置分支断言启动通过。

[fstab.init](https://github.com/openwrt/openwrt/blob/4da53efc2fe744601e6189492dbd06b8930d72b8/package/system/fstools/files/fstab.init) START=11，boot 执行 /sbin/block mount。若在其阶段挂载整个 /var，可能遮蔽 START=10 已初始化的内容；若原有 /var 仍为指向 /tmp 的链接，直接 mount 到 /var 可能覆盖整个 /tmp。禁止在生产实例直接尝试此做法。OpenWrt 的 /etc/config/fstab 与普通 Linux /etc/fstab 并非同一种接口，目录 bind 是否可直接由 block-mount 表达需独立验证，不能假定支持。

### 4.2 已审核使用方

| 组件 | 路径/行为 | 初步判断 |
|---|---|---|
| 内核、OverlayFS | 无已发现的 /var 布局专属修改需求 | 低耦合，仍需启动验收 |
| Dropbear | /var/run/*.pid | 原生保留易失路径 |
| dnsmasq | /var/etc 生成配置、/var/run PID、/tmp/dhcp.leases、/tmp/resolv.conf.d | 多数可沿用；生成配置陈旧风险需查 |
| UCI 及系统设置 | /tmp/.uci、/tmp/TZ、/tmp/localtime | 仍易失 |
| base-files 用户/组操作 | lock /var/lock/group、/var/lock/passwd | 审核锁语义，不能将锁文件存在等同持锁 |
| logd/logread | /var/run PID；日志输出取决于配置 | 检查文件日志、wtmp/lastlog 容量 |
| sysupgrade | /tmp/sysupgrade*，按备份清单保存配置 | /tmp 不变；状态跨升级保留不能想当然 |

关键证据链接：[dnsmasq.init](https://github.com/openwrt/openwrt/blob/4da53efc2fe744601e6189492dbd06b8930d72b8/package/network/services/dnsmasq/files/dnsmasq.init)、[dropbear.init](https://github.com/openwrt/openwrt/blob/4da53efc2fe744601e6189492dbd06b8930d72b8/package/network/services/dropbear/files/dropbear.init)、[functions.sh](https://github.com/openwrt/openwrt/blob/4da53efc2fe744601e6189492dbd06b8930d72b8/package/base-files/files/lib/functions.sh)、[system init](https://github.com/openwrt/openwrt/blob/4da53efc2fe744601e6189492dbd06b8930d72b8/package/base-files/files/etc/init.d/system)、[log.init](https://github.com/openwrt/openwrt/blob/4da53efc2fe744601e6189492dbd06b8930d72b8/package/system/ubox/files/log.init)、[sysupgrade](https://github.com/openwrt/openwrt/blob/4da53efc2fe744601e6189492dbd06b8930d72b8/package/base-files/files/sbin/sysupgrade)。

### 4.3 已发现的具体语义风险：DNSSEC 时间有效标记

dnsmasq.init 定义 TIMEVALIDFILE=/var/state/dnsmasqsec；在特定 DNSSEC/NTP 配置条件下，若该文件不存在，则添加 --dnssec-no-timecheck。对应 [dnsmasqsec.hotplug](https://github.com/openwrt/openwrt/blob/4da53efc2fe744601e6189492dbd06b8930d72b8/package/network/services/dnsmasq/files/dnsmasqsec.hotplug) 在 NTP stratum 事件中创建该标记。

如果文件跨重启保留，上一轮时间同步成功不代表本轮时间可信。可能影响无可靠 RTC 设备在 NTP 同步前的 DNSSEC 行为。这是代码级风险推断，不是已经复现的故障。现有 pogowrt 配方禁用 dnsmasq、odhcpd 开机启动，luci 配方沿用默认，因此不能仅凭 pogowrt 的启动成功宣布全体系兼容。

/var/lock 可能含依赖文件存在性或 PID 的状态；内核 flock 锁本身随进程/文件描述符释放，残留文件不一定意味着死锁。/var/etc 生成文件、/var/tmp、/var/log、其他软件包 /var/lib 状态均需按真实用途判断。日志写入及持久缓存可能增加 XFS 空间占用和介质写入；不以牺牲稳定性换取未经测量的内存收益。

定性结论：源码耦合极低，构建修改极小；运行时语义耦合中等，完整回归成本中等。当前仅审核代表性组件，未遍历全部固定 feeds 或外部 procd/fstools 源码、未审计所有实际安装包。

## 5. 实施层次与选择

| 方案 | 最小动作 | 代价及约束 |
|---|---|---|
| A：原生 Kconfig | configs/openwrt.config 增加 CONFIG_TARGET_ROOTFS_PERSIST_VAR=y | 新建 base-files 与 IB；上游源码零补丁；影响所有使用该 base-files 的角色 |
| B：RootFS 组装层 | 对独立 images 配方做目录布局转换 | 可复用 IB；需要验证转换位于安装/prepare_rootfs 与镜像生成的正确时点，包文件所有权及升级行为 |
| C：设备实例层 | 对明确需要持久状态的子目录做 bind mount 或 symlink | 无需重新构建；需启动顺序、持久来源、失败准入及回退；保留全局 /var 默认布局 |

A 是首选原生研究入口，而非本次选定的生产方案。现有 [configs/openwrt.config](https://github.com/SiliCAT/pogowrt-root/blob/bb48081f443dbedb7c38dcfe9b1758a733cf8330/configs/openwrt.config) 未启用该选项。项目 [build.yml](https://github.com/SiliCAT/pogowrt-root/blob/bb48081f443dbedb7c38dcfe9b1758a733cf8330/.github/workflows/build.yml) 会合成配置、make defconfig、构建并导出 IB。base-files 的 PKG_CONFIG_DEPENDS 中没有直接列出 PERSIST_VAR，增量失效机制未证实；使用干净构建或明确重建并检查包内容，不假定旧 base-files 自动更新。

B 处于更外层：[build-rootfs.py](https://github.com/SiliCAT/pogowrt-root/blob/bb48081f443dbedb7c38dcfe9b1758a733cf8330/scripts/build-rootfs.py) 使用 FILES= 注入所选配方；[IB Makefile](https://github.com/openwrt/openwrt/blob/4da53efc2fe744601e6189492dbd06b8930d72b8/target/imagebuilder/files/Makefile) 先 package_install，再 prepare_rootfs，再 build_image。[rootfs.mk](https://github.com/openwrt/openwrt/blob/4da53efc2fe744601e6189492dbd06b8930d72b8/include/rootfs.mk) 包含 /var/lock 创建及 /tmp 清理等行为。IB 仅安装预构建 base-files；单纯传 CONFIG_TARGET_ROOTFS_PERSIST_VAR=y 不会重新编译包。不可直接假定 FILES= 安全替换目录符号链接，更不能在只读镜像或运行中根目录上盲目替换 /var。需在隔离组装目录做路径、符号链接、所有权、打包内容和升级实验。

C 是保底方案，也是 DRBD 当前部署层合同。只映射 /var/lib/drbd 时，不影响其他服务的易失状态。候选源 /srv/drbd-state 应位于独立于 DRBD 启动的持久根存储；bind mount 与符号链接待测试，不自动迁移或覆盖已有节点数据。无需额外 LVM 卷的判断以现有空间与实际底层依赖为前提。

## 6. 候选混合布局（仅供后续讨论）

保留原生 PERSIST_VAR 的 /var/run -> /tmp/run；如实测需要，考虑外层将 /var/lock、/var/state、/var/etc 保持易失。/var/lib 按业务持久化，/var/log、/var/cache、/var/tmp 按容量与生命周期管理。任何新增链接必须有创建目标目录的时序设计，防止悬空链接、挂载遮盖、路径冲突和软件包升级覆盖。不能将该候选视为已批准的第二份补丁。

## 7. 拟议单变量研究计划

| 阶段 | 工作 | 可核验证据/退出条件 |
|---|---|---|
| V00 | 冻结源码、feeds、当前构建输入、包清单、设备启动与存储布局 | 记录完整版本、实际 /proc/mounts、/proc/self/mountinfo、服务、文件和链接清单 |
| V01 | 按原配置构建/选取可比对照 A | 保存 .config、base-files 包、镜像/IB 摘要与目录清单，核实 /var -> tmp |
| V02 | 在独立实验分支仅增加 PERSIST_VAR=y | clean build；defconfig 值、base-files/IB/SquashFS/tar 内容对照；不得引入混合布局修订 |
| V03 | 隔离设备冷启动、普通重启 | /var/lib 哨兵跨重启保留，/tmp 与 /var/run 哨兵消失；检查 /run/lock、挂载时序、网络、SSH、服务、锁、日志 |
| V04 | 针对原生模式做回归 | DNSSEC 时间标记在未同步启动的行为；分别检查 pogowrt 与 luci 角色；包升级/卸载、异常关机、容量压力、状态保留和回退 |
| V05 | 若出现明确问题，逐项测试外层最小修订 | 一个变量一次实验；先测试最外层布局，再考虑上游补丁；记录所有新增业务及依赖 |
| V06 | 决策及结项 | 原生模式准入、角色化混合布局准入，或放弃全局变更、保留实例子目录映射 |

验收前不变更生产设备，不删除 /var 或 /tmp，不触碰生产 OverlayFS 的 upper/work 目录。使用独立测试镜像及写层；预先保存配置、启动介质和回退路径。资源实验保持既有 16 MiB 内存保护水位，不降低水位换取结果。比较 MemAvailable、Slab、Swap、直接回收、磁盘写入、日志增长和启动耗时；以相同工作负载和采样条件判断收益。不承诺 tmpfs 布局改变必然降低常驻内存。

若原生配置导致大量服务隐式假设失效、外层修订持续扩大或难以稳定回退，则停止全局 /var 改造，采用按应用子目录持久化。最终状态必须由实测证据决定，不以构建成功替代运行验收。

## 8. 当前阶段结论

已证实：固定 OpenWrt 源码存在原生开关与相应 base-files 安装分支，现有 pogowrt-root 支持在配置层接入；已识别 /var/state/dnsmasqsec 的潜在语义风险、/var/lock 清理及 fstab 时序问题。未证实：新镜像启动、完整 feeds 兼容性、实际内存收益、持久状态跨重启及升级、外层布局转换实现。

**本课题暂以草稿沉淀；DRBD 主线不等待本课题。** 以后经批准再创建独立实验分支，并先做仅一行 Kconfig 变化的原生 A/B 实验。当前不改 configs、scripts、images、workflows、内核或上游源码。
