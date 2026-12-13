# PogoWrt

为 PogoPlug V4 编译基础镜像和自包含 ImageBuilder，再使用指定的 ImageBuilder 组装 `pogowrt`、`pogowrt-lab` 或 `luci` 配方，导出 SquashFS 和根目录 tar.gz 归档。

## 独立工程基线

2026-12-12 从 [SiliCAT/pogowrt-root 冻结源码](https://github.com/SiliCAT/pogowrt-root/tree/2cabc80fbe533787d360803d0e6dbbe847bd5dc8) 按白名单提取 49 个文件（[Import a961a6b](https://github.com/SiliCAT/PogoWrt/commit/a961a6bb844a69d2ced5941ad6316d21cbd5bd53)）；全部 Git blob SHA 与模式一致。随后仅解除 ExitRD 专项组装、报告和测试耦合。原仓库、历史分支、实验工作流与证据原地保留，不因迁移而删除或改名。

本仓库负责 Kernel、ImageBuilder、RootFS、通用 Layout 及实例配方；原生启动入口、内核配置、固定上游版本、软件包选择和实际配方文件不变。历史 [Run 39735742145](https://github.com/SiliCAT/pogowrt-root/actions/runs/39735742145) 及 [实验机配方 L01–L07](images/pogowrt-lab/README.md) 为来源证据，不代表新仓库构建或实机验收。新仓库先执行自己的源码构建，再使用其 IB Artifact ID 组装三种配方；不直接传入老仓库的 Artifact ID。老仓库继续保留用于磨合和复现，后续清理另议。

## 仓库结构和两个阶段

```text
.github/workflows/
  build.yml                  源码编译：基础镜像、IB、证据
  build-rootfs.yml           使用指定 IB：所选配方的 rootfs、证据
configs/
  openwrt.config             设备、BusyBox 和 IB 构建选项
  kernel.config              内核定制
  ib-extra.config            为 IB 额外编译的软件包，通常选为 m
  packages/base.list         两个阶段共用的基础软件包名称
images/pogowrt/              静态 IPv4、hostname、DHCP 和防火墙配置
  packages.list              额外软件包，目前为空
  disabled-services.list     dnsmasq、odhcpd 不开机启动
  files/                     配置文件和 hostname 首次启动脚本
images/pogowrt-lab/          实验机配方：LAN DHCP Client（见配方文档）
images/luci/                 独立的 LuCI 配方
  packages.list              额外安装 luci
  disabled-services.list     为空，沿用包默认启动设置
  files/                     此配方的注入文件
files/sbin/sd-init           源码构建使用的早期启动入口
layouts/                    persistent-lvm 与 single-fat-loop 通用布局
scripts/                    配置合成、IB 调用、镜像导出及观察报告
tests/                      使用临时数据验证辅助工具
```

`build.yml` 从固定源码、feeds 和配置生成基础镜像及 IB。`build-rootfs.yml` 根据用户指定的 IB Artifact ID 下载 IB，用当前选定分支中的组装配方生成外置 rootfs。两个工作流均只手动触发；不自动选择“最新 IB”，也不自动连锁启动。

## 构建输入和能力

源码构建的输入是：

| 文件 | 用途 |
|---|---|
| `configs/openwrt.config` | 设备、BusyBox 定制和生成 IB 的选项 |
| `configs/packages/base.list` | 基础软件包，每行一个名称；源码构建选为 `y`，IB 组装时也安装 |
| `configs/ib-extra.config` | 为 IB 额外编译的软件包，目前为 `CONFIG_PACKAGE_luci=m` |
| `configs/kernel.config` | 内建 LIO 核心、块设备后端、iSCSI target |
| `files/sbin/sd-init` | USB（默认）/ MMC 通用早期启动入口，权限为 0755 |

软件包选择包含 blkid、losetup、util-linux flock、loop、VFAT、F2FS、XFS、USB 存储、LVM 工具及 NFSv4 客户端。NFSv4 使用 `kmod-fs-nfs-v4` 和 `nfs-utils-v4`，依赖由 OpenWrt 配置系统展开。

`CONFIG_IB=y` 让官方构建流程生成 ImageBuilder，`CONFIG_IB_STANDALONE=y` 将本次已编译的软件包归档一起包含进去。这些选项不表示编译或收录所有 feeds 软件包。

工作流调用 `scripts/prepare-build-config.py`，依次合并 `openwrt.config`、由基础包清单生成的 `CONFIG_PACKAGE_包名=y`、`ib-extra.config`，写入上游源码目录的 `.config`；随后执行官方 `make defconfig` 展开依赖。合并前的三个输入保持原样，合并结果保存为 `evidence/openwrt.config.input`。同一个配置项应只在一个输入中定义。

对普通软件包，`y` 表示编译并安装进基础镜像，`m` 表示编译成包供后续使用。LuCI 在额外片段中选为 `m`，由完整构建编译并纳入 standalone IB；基础镜像不因该项选择而安装 LuCI。依赖可能被其他选择提升为 `y`，最终值由报告记录。`ib-extra.config` 不放设备、内核或 BusyBox 选项。

NFSv4 作为镜像中的可用能力选入。通用 V4 早期启动入口仍为 `/sbin/sd-init`（v0.2），通过内核命令行选择启动介质，只读挂载匹配的 LABEL=BOOT FAT 分区，再交接给 FAT 内部 `/boot/init`（运行路径 `/boot/boot/init`）。两种 Layout 继续使用 BOOT_DEV / BOOT_MNT=/boot，无需感知 USB 或 MMC。

### V4 通用启动约定

| 内核参数 | 行为 |
|---|---|
| `rdinit=/sbin/sd-init`，未指定 pogowrt.boot | USB（默认，不回退到 MMC） |
| `pogowrt.boot=usb` | USB |
| `pogowrt.boot=mmc` | MMC/SD，原有 SD 启动环境需显式传参 |
| `pogowrt.boot_uuid=XXXX-XXXX` | 可选 FAT UUID，在所选介质内进一步限制 LABEL=BOOT（不区分十六进制大小写） |

不固定 USB 端口、控制器 PCI ID、设备序号或 UUID，不按 sdX 名称推断 USB；通过 sysfs 祖先 subsystem 区分 USB/MMC，排除 SATA/iSCSI 等非 USB SCSI 磁盘。加载驱动后完整扫描 15 秒以容纳异步枚举；发现多个匹配、参数重复/非法、未找到匹配、挂载/脚本检查失败时进入维修循环，不自动跨介质回退。仅接受分区上的 VFAT LABEL=BOOT；全盘无分区 FAT 不在本次契约。扫描窗口不能保证发现任意迟到或热插拔设备；多启动盘应显式指定唯一 UUID，克隆 UUID 仍有歧义。该参数由 U-Boot 或其它加载器提供，未指定 UUID 时只能保证选定介质内唯一匹配，不能凭空证明就是加载内核的那一分区。

显式基础包增加 kmod-usb2、kmod-usb3、kmod-usb-storage-uas，依赖展开 USB core、EHCI、xHCI core/PCI/platform、SCSI 及 BOT/UAS；早期按介质加载驱动，允许内建或不适用的控制器，记录模块加载错误，实际设备发现和 FAT 挂载仍必须成立。Linux USB3 支持不等于 U-Boot 支持 USB3 端口启动。

通用手工引导契约（具体 U-Boot 环境、loadaddr、命令版本与自动引导入口由设备管理员决定）：

```
if usb start; then
    if fatload usb ${usb_bootpart} ${loadaddr} /openwrt/lio-uImage; then
        setenv bootargs ${pogowrt_bootargs} rdinit=/sbin/sd-init pogowrt.boot=usb
        bootm ${loadaddr}
    fi
fi
```

以上仅示例：usb_bootpart（例如 0:1）、loadaddr、pogowrt_bootargs（含本机所需 console 等参数且不含重复 rdinit/pogowrt.boot）由现有引导环境设置；只有成功加载镜像才执行 bootm。可将此片段接入现有 autoboot/uenvcmd，不假定所有版本的 U-Boot 都自动读取 uEnv.txt。不能直接覆盖各机器现有 bootargs 或 bootcmd；MMC 使用相应 mmc 设备和 pogowrt.boot=mmc。仓库不修改 U-Boot/NAND，不提供绑定某一实验机的 saveenv 操作；自动引导必须由现有 U-Boot 启动策略调用本入口。更新 sd-init 需重新源码构建 lio-uImage，旧版 SD bootargs 需迁移。FAT 上 Layout 脚本由 layouts/ 提供，boot/uEnv.txt 的部署由具体引导环境决定。实机冷启动、USB2/USB3/BOT/UAS、MMC 及双介质回归仍待验证。

## 固定版本

- OpenWrt 标签：`v25.12.0`。
- OpenWrt 提交：`4da53efc2fe744601e6189492dbd06b8930d72b8`。
- 目标：`kirkwood/generic`，设备：`cloudengines_pogoplugv4`，ARMv5TE。
- 主源码和 feeds 使用 OpenWrt 官方 GitHub 镜像。

| Feed | 固定提交 |
|---|---|
| packages | `506c37591d7cd9b3cfd812e69e708349268f9865` |
| luci | `27a9c0c94264063894d40420956696d19b175744` |
| routing | `662b57dff7d20634f2b8676400cf4299611cfe4b` |
| telephony | `2618106d5846a4a542fdf5809f0d3ed228ce439b` |
| video | `094bf58da6682f895255a35a84349a79dab4bf95` |

固定版本以 `.github/workflows/build.yml` 为准；更新版本时应同步记录变更并重新构建、观察。首版不使用历史工具链或构建目录缓存。

## 手动运行

工作流和输入文件推送到 GitHub 后使用以下入口；`workflow_dispatch` 的工作流定义需先存在于仓库默认分支。

1. 打开仓库的 **Actions** 页面。
2. 选择 **Build OpenWrt for PogoPlug V4**。
3. 点击 **Run workflow**，选择构建分支并启动。
4. 在运行页面查看日志和下载区。

这是源码编译阶段。需要生成包含 LuCI 软件包的新 IB 时，应运行包含本次配置调整的提交；之前没有选择 LuCI 的 IB 不具备这套离线组装所需的软件包。修改仓库不会改变已经启动的运行使用的提交。

工作流使用 `ubuntu-24.04` amd64 托管构建机，以普通用户执行 OpenWrt make。安装依赖时使用 sudo。构建顺序为固定源码和 feeds、导入输入、`make defconfig`、`make download -j2 V=s`、分阶段完成内核配置和固件编译、生成观测报告、导出、上传。

在 OpenWrt 源码根目录中，构建分为两次调用：

```sh
make -j2 -f Makefile -f "$PROJECT_DIR/scripts/kernel-olddefconfig.mk" \
  V=s pogowrt-kernel-olddefconfig
make -j2 V=s
```

`PROJECT_DIR` 指向本仓库的绝对路径；工作流中对应 `$GITHUB_WORKSPACE/project`。第一条命令同时加载官方 Makefile 和本仓库的附加 Makefile。附加目标先复用官方 `prepare_kernel_conf` 准备工具链及 quilt，再进入 Kirkwood 目标，执行官方 `.configured` 目标合并内核配置，最后单独调用内核的 `olddefconfig`。第二条命令继续官方完整构建。顶层 `make defconfig` 展开 OpenWrt 软件包配置，与内核的配置展开不同。

附加 Makefile 保存在本仓库，不修改官方构建代码。该调用方式依赖当前固定版本中的目标和变量，升级 OpenWrt 时需要重新核对。两次调用之间不更改配置、feeds 或源码；在合并输入不变时，官方流程会保留已补全的内核 `.config`。如果调整输入，应重新执行第一条命令。此流程用于补全启用 LIO 后出现的新选项，避免在 `TCM_FILEIO` 等处进入交互提问。

内核配置阶段的输出保存为 `evidence/kernel-olddefconfig.log`，两个阶段的输出和合计耗时保存在 `evidence/build.log`，共享原来的 300 分钟步骤上限。依赖条件不满足时，Kconfig 仍可能调整要求的功能，最终值由现有报告记录。

整个 job 上限为 360 分钟，完整编译步骤上限为 300 分钟。运行 39735742145 中，尚未启用 ImageBuilder 的构建步骤耗时约 55 分 10 秒，末尾磁盘剩余约 75 GB；新增 IB 打包的耗时和体积尚待记录。工作流只配置手动触发。

## 下载交付物

| Artifact | 内容 |
|---|---|
| `pogov4-images-<run_id>-<run_attempt>` | ZIP，包含 `openwrt/lio-uImage` 和 `openwrt/lio-root-aligned.squashfs` |
| `pogov4-evidence-<run_id>-<run_attempt>.tar.gz` | 直接下载的证据归档，内部目录为 `evidence/` |
| `pogov4-imagebuilder-<run_id>-<run_attempt>.tar.zst` | 直接下载的官方 ImageBuilder 归档，包含本次已编译的软件包 |

SquashFS 对构建原文件的副本补零到 4096 字节边界，构建原文件不改动。报告记录原长度、导出长度、原始前缀摘要和追加字节信息。

证据包含项目提交、源码和 feeds 版本、原始输入、配置快照、软件包 manifest、日志、资源记录以及 JSON 报告。tar 归档保留 `.config` 等隐藏文件和原始脚本权限。保留期限沿用仓库设置，下载入口和 artifact 摘要会出现在运行摘要中。

IB 由官方构建流程在 `bin/targets/kirkwood/generic/` 中生成。工作流原样复制归档，仅将外部文件名改为上表中的名称，归档内的顶层目录名保持原样。上传使用 `archive: false`，不会在 `.tar.zst` 外再套一层 ZIP；权限、隐藏文件和链接保留在官方归档中。`evidence/imagebuilder-report.json` 记录 IB 配置值、构建及导出文件的候选路径、大小、权限和 SHA-256；缺少信息时记录原因。

镜像和 IB 分别以各自导出操作完成为上传前提。IB 导出在完整编译完成后执行，即使镜像导出操作报错，仍会尝试导出 IB。证据收集、打包和上传在前面步骤报错后也尽量执行。运行取消、总时限耗尽或基础设施故障可能使收尾操作无法完成。首版使用 Actions artifacts 交付文件。

## 使用 ImageBuilder

源码工作流完成后，在运行摘要的交付物表中找到 ImageBuilder 对应的 **Artifact ID**，不要填写 Kernel 镜像包的 Artifact ID、Workflow Run ID 或提交号。

在 **Actions → Assemble rootfs from ImageBuilder → Run workflow** 中选择组装配方所在分支，填写：

| 输入 | 含义 |
|---|---|
| `image` | 配方，`pogowrt`（默认）、`pogowrt-lab` 或 `luci` |
| `ib_artifact_id` | 本仓库中已上传的 ImageBuilder Artifact ID，例如首次源码构建的 `16616885482`（保留期内有效） |

工作流使用自动提供的 `github.token`，授予 `contents: read` 和 `actions: read`，按 ID 查询同仓库 Artifact 元数据，保留原始响应 `evidence/ib-artifact.json`。解析 `workflow_run.id` 和实际文件名中的构建尝试次数，确认输入是 `pogov4-imagebuilder-<run_id>-<run_attempt>.tar.zst` 且 Run ID 一致、尚未过期。输入无法定位或类型错误属于输入解析失败，不是固件验收检查。随后固定版本的 `actions/download-artifact` v8 按 Artifact ID 和解析所得 Run ID 下载原始文件，摘要不一致时保留下载操作自身的错误。无需个人令牌，不自动选择最新 IB，不下载 Kernel 镜像包。Run ID、Attempt、Artifact 元数据和本地文件摘要继续记录于来源报告；用户不再填写旧的两项参数。

解压后，`scripts/build-rootfs.py --image <配方名>` 合并 `configs/packages/base.list` 和 `images/<配方名>/packages.list`，调用官方 IB 的 `make image`。清单允许空行、`#` 注释和每行一个包名；重复名称只安装一次。包依赖由 IB 的包管理器计算。

组装前，助手补充两项宿主准备：为缺少 `repositories` 的 standalone IB 创建空文件，保留已有文件内容；将本仓库 `configs/imagebuilder/openssl.cnf` 复制为 `work/imagebuilder-openssl.cnf`，通过 `OPENSSL_CONF` 传给 make 和签名工具，避免沿用原构建机的绝对配置路径。该配置兼容 IB 附带的 LibreSSL 4.2.1，不加载宿主 OpenSSL 3 的 providers 模块。手动运行助手时可用 `--openssl-config <路径>` 指定其他兼容配置。

这些操作不添加远程包源、不关闭签名校验，也不屏蔽错误输出。配置文件复制、make 和签名操作保留自身执行结果。`assembly-inputs.json` 记录 OpenSSL 配置源与实际传入路径；观察报告保存 repositories 内容及宿主配置副本和摘要，仍只记录观察，不根据检查项控制流程。

`images/<配方名>/disabled-services.list` 每行列一个服务名，传给官方 IB 的 `DISABLED_SERVICES` 参数。IB 取消相应的自动启动链接，保留软件包及配置，不通过首次启动脚本停用服务。`pogowrt`、`pogowrt-lab` 均列出 `dnsmasq`、`odhcpd`，`luci` 清单为空。三种配方不自动继承彼此的文件和服务设置。

`pogowrt` 使用静态 IPv4 `172.16.16.1/24`，保留 `br-lan`/`eth0`，不配置默认网关和 DNS；关闭 LAN 的 IPv6，不整机禁用 IPv6。hostname 由 `99-pogowrt-hostname` 在首次启动时设为 `PogoWrt`。配置细节见 [PogoWrt 配方](images/pogowrt/README.md)。它不追加 LuCI，可使用包含所需基础包的既有 IB。

`pogowrt-lab` 为 DHCP Client 实验机配方，相比 `pogowrt` 仅修改 LAN 网络配置，不改变软件包和禁用服务设置；详见 [实验机配方](images/pogowrt-lab/README.md)。

`images/luci/packages.list` 当前选择 `luci` 集合包，由它带入界面、主题、uhttpd、RPC 支持等依赖。仅在此列表新增一个包，不会让旧 IB 自动拥有该包；需要额外预编译时，同步调整 `configs/ib-extra.config` 并重新生成 IB。

组装产物为：

| Artifact | 内容 |
|---|---|
| `pogov4-<image>-rootfs-<run_id>-<run_attempt>` | ZIP，包含 `<image>/<image>-root-aligned.squashfs` 和 `<image>/<image>-rootfs.tar.gz` |
| `pogov4-<image>-evidence-<run_id>-<run_attempt>.tar.gz` | IB 来源运行及提交、IB 摘要、组装参数、注入文件和服务清单、安装包 manifest、日志和观察报告 |

源码构建的基础镜像和各 IB 配方共用 `scripts/export-rootfs.py`，只对 SquashFS 副本补零到 4096 字节边界。IB 同时使用 `CONFIG_TARGET_ROOTFS_TARGZ=y` 从组装目录直接生成官方根目录归档，导出时原样复制，不从 SquashFS 反向提取。

报告记录 SquashFS 原始前缀摘要和追加字节、tar.gz 摘要、注入配置内容和权限，以及禁用服务启动链接的实际观察值，不根据观察结果控制上传。hostname 在组装阶段观察的是首次启动脚本，实际生效仍需启动观察。选择 `luci` 时还记录界面入口和服务信息，不在 amd64 构建机运行 ARM 服务。

`images/<配方名>/files/` 是注入目录。构建助手将它复制为 `work/<配方名>-files/`，保留权限、隐藏文件和符号链接，排除用于跟踪空目录的 `.gitkeep`。`pogowrt` 提供三个 UCI 配置文件和 hostname 脚本，`luci` 暂沿用包内默认配置。注入文件也保存在证据中。现有 `files/sbin/sd-init` 保持用于源码构建的早期启动入口，不自动注入这些外置 rootfs。

若需要在自己的 Linux x86_64 环境使用 IB，安装 GNU make、tar、zstd 及 IB 所需的宿主依赖，用 `tar --zstd -xf` 解压，进入归档中的 `openwrt-imagebuilder-…` 顶层目录，先执行 `make info` 查看设备配置。

如果需要保留本仓库选入的软件包，组装时应显式传入 `PACKAGES`。本地仓库收录某个软件包，并不表示每次组装都会自动安装它。下面的 `FILES` 需要替换为准备好的文件目录的绝对路径：

```sh
make image PROFILE=cloudengines_pogoplugv4 \
  PACKAGES="blkid flock losetup kmod-loop kmod-fs-vfat kmod-fs-f2fs kmod-fs-nfs-v4 kmod-fs-xfs kmod-usb-storage lvm2 nfs-utils-v4 luci" \
  FILES="/绝对路径/自定义files目录"
```

手动调用时，`FILES` 下的 `etc/config/network` 同样可以注入静态 IP。官方 IB 不会自动收录源码构建时通过 `files/` 注入的全部自定义文件；应明确选择需要的文件目录。新工作流通过各配方的 `files/` 管理它们。

该 IB 携带本次定制的预编译内核和已编译软件包，适合重新组装外置 rootfs 和设备镜像；未编译的软件包不在离线仓库中。新内核模块需要来自匹配的内核构建。IB 不重新编译 Linux，也不重新生成内嵌 initramfs 的内核。因此它不能把更新后的 `sd-init` 或网络配置编入新的 `lio-uImage`，更新内嵌 rootfs 仍使用源码构建流程。

## 检查只生成报告

每项观测具有四个字段：

| 字段 | 内容 |
|---|---|
| `item` | 项目 |
| `requirement` | 要求值或描述 |
| `observed` | 实际观察值 |
| `unavailable_reason` | 无法取得信息的原因；无此情况时为 null |

报告不输出通过/失败或整体合格结论，也不根据观察值退出、拦截、跳过、重试或修复流程。信息缺失时记录原因，并继续采集其他独立项目。下载、复制、配置生成、编译、打包、上传等操作保留自身的执行结果；报告工具自身运行或写出故障也不隐藏。

运行状态和报告生成完成不等同于固件能力或实机启动已验收。NFS 工具、依赖和模块同样只记录配置值及文件观察；当前不会在 amd64 构建机执行 ARM 程序。

## 开发与本地验证

辅助脚本位于 `scripts/`，仅依赖 Python 标准库；ELF 信息采集调用宿主 `readelf`，来源运行元数据由宿主 `gh api` 采集。来源报告中 API 信息无法取得时记录原因，仍采集其他项目；若必需的 IB 输入解析或下载失败，执行操作如实报错。工作流使用 `project/` 放置本仓库，源码阶段使用 `work/openwrt/`，组装阶段使用 `work/imagebuilder/`；`evidence/`、`artifacts/`、`delivery/` 分别存放证据、镜像副本和证据包。

报告行为和分阶段调用测试使用临时目录及模拟数据；分阶段调用测试还需要 GNU make。可执行：

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```

这些测试覆盖配置合成、配方选择、共用包清单、禁用服务参数及观察值、IB 调用参数、注入文件权限和链接、导出补零、失败操作的退出结果、报告行为及阶段调用顺序。IB 调用测试使用临时 Makefile，不运行真实 IB 或完整 OpenWrt 构建，也不代表真实固件已完成验收。后续自动化协作遵循 `AGENTS.md` 中的报告原则。
