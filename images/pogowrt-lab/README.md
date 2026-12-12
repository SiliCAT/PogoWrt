# PogoWrt 实验机 RootFS 配方（pogowrt-lab）

状态：L01–L07 构建与静态产物审核完成；L08 空白介质首次实机启动仍 OPEN，延期至下一次独立实验介质部署。不将静态审核视为实机验收，不中断当前 F06.03 实验。

以 pogowrt 为底本做最小增量衍生，唯一业务差异为 /etc/config/network 的 lan 接口从静态 IPv4 改为 DHCP Client，并删除原静态 ipaddr。保留 loopback、br-lan、eth0、原 IPv6 设置、hostname、软件包、禁用服务与防火墙。dnsmasq、odhcpd 继续禁止自动启动；不提供 DHCP Server。DHCP 获取失败时不得配置生产静态地址作为回退。

目的：避免空白实验机在首次接入网络时使用与生产实例冲突的固定地址。实验机仍需可信网络与 SSH 认证；本配方不是生产安全加固方案，也不保证任意 DHCP 网络不存在地址冲突。复用旧 upper 时其配置可能覆盖本配方；首次验收用全新可写层，并在接网前从串口确认配置与原静态地址不存在。

## 构建与后续部署顺序

1. 使用既有 ImageBuilder（Run 48757046846，attempt 1）构建 image=pogowrt-lab，layout=none；核对构建日志、产物实际配置、软件包与禁用服务，保持现有报告只记录观察值的原则。
2. 与 pogowrt 对照，确认仅有预期网络配置差异（构建生成内容另按实际记录），然后在独立实验介质上验证首次启动、无旧静态地址、DHCP 获取及网关/DNS/路由。
3. 如需搭配 single-fat-loop-exitrd，另行选择 layout=single-fat-loop-exitrd 组装并验证 /.exitrd 静态锚点。新 SquashFS 摘要不同，必须生成与新输入匹配的 Runtime 和 Bootstrap；不得套用已经冻结的 F06.02 交付物，也不解除现有摘要准入。本配方提交不改变当前 ExitRD 实机实验所用的任何产物。

当前 F06.03 实验机采用原有冻结 RootFS，通过可写 overlay 修改 UCI 启用 DHCP；已经取得网络接入证据，但不是本新配方的构建/首次启动验收。

原 pogowrt、luci 配方与内核构建不变；沿用独立 RootFS/布局参数及 ImageBuilder，不引入配方继承框架。

## 2026-12-12 — L01–L07 收尾证据

配方提交 6ba4792112205f44c26bcbbda8b6bce3351968ef。原有回归 [Run 48951248081](https://github.com/SiliCAT/pogowrt-root/actions/runs/48951248081) 的 fixture 18 项 OK，普通和 ExitRD 原 pogowrt 构建成功；原 ExitRD SquashFS 再构建摘要仍为 322f31850a71fc2a83b45076a08520f5d42f1762957435932b35f4b783c72f9a。专项 [Run 48951746015](https://github.com/SiliCAT/pogowrt-root/actions/runs/48951746015)（b48e948a84626acefdc865b5f51e21ccab84285e，attempt 1）assemble 150560370257、observe 150560578734 成功。实际 IB SHA256 24d0de64296f3b46d6b0274626092fec9e9f9321752bfb8e241282eb8ec4b38c，与冻结 IB Artifact 16514817203 一致。

| 交付物 | Artifact |
|---|---|
| 普通 pogowrt-lab RootFS | [16607690019](https://github.com/SiliCAT/pogowrt-root/actions/runs/48951746015/artifacts/16607690019) |
| 完整组装证据 | [16607078837](https://github.com/SiliCAT/pogowrt-root/actions/runs/48951746015/artifacts/16607078837) |
| A/B 对照证据 | [16607351785](https://github.com/SiliCAT/pogowrt-root/actions/runs/48951746015/artifacts/16607351785) |

A 组使用已构建 Artifact 16606787534，SquashFS SHA256 aaa183cb110590bbaeec9d1a8288e4754c9d0a16b679f7427a084cb7a3b61629。B 组实际导出原始 SquashFS 4970438 bytes，补零2106 bytes，对齐后4972544 bytes；原始前缀摘要一致；tar.gz 导出摘要与源一致。B 组交付文件摘要（来自 runner 实际 sha256sum，未在工作机另行复算）：

```text
b73780ead03138fb26d9c724f32b311e76f299d38539476f2733a04a69fd549b  pogowrt-lab-root-aligned.squashfs
5a01f10cb674ead2f673b054c43b150c15b194718fea717d161705af31da4e57  pogowrt-lab-rootfs.tar.gz
```

交付 ZIP Artifact digest sha256:f03caab4aefb6a4163aecb7a8ca06524d884e50f5e5e96d80ee9a7b2dfdd2aa8；对照 ZIP digest sha256:14d81b6bddf67bba61004ee0f7ad58f844bc801fdd694a7c891413c2d4ec7538；组装证据 digest sha256:9bbfcabc3fdc1032f0f0ae28fbd69e2984bc4837182f3c03c2852fa22a578d1e。证据有保留期限，不是永久发布。

实际两份 SquashFS 解包：各1026路径（667普通文件、81目录、277符号链接、1设备节点）；无增删、无无法读取路径、无时间戳/目录子项差异，hardlink组均为空。唯一内容/元数据差异 /etc/config/network，364→325 bytes，0644/uid0/gid0/xattrs{} 不变；原文件 SHA256 7c344fa07b9f75e2d3c787851ad1ec1cdccedfdacfca50e3675515ce6648f7b0，新文件 SHA256 530b257714a6ad69f828eea6d294c748f18056ebe5a4af884189668e4eac555c。两份实际 network 与各自配方一致；dhcp/firewall 与原配方一致；dnsmasq/odhcpd 启动链接均为空，/.exitrd 和 /boot 均未注入。L01–L07 人工审核通过，报告本身未提供合格判决。

L08 保留：下一次新介质、全新 upper、拔网线首启，确认 lan.proto=dhcp、无原静态 ipaddr、无 172.16.16.1 地址和 DHCP server 启动；可信网络接入并观察 lease、网关、DNS/路由。DHCP 不可用时保持无租约状态，不能声称已经实测此路径；不复用旧 upper。先设安全认证，再远程访问。普通 RootFS 与 ExitRD 组合是独立输入，当前不构建后者，不改 F06.02 冻结输入，不合并 main。主线回到 F06.03/F06.04。
