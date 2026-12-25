# Cube BMC 部署

## 设备实例标识

在门户添加 BMC 时可指定未使用的完整 UUID，留空由门户生成。将接入结果中的 instance 与设备资产记录一起保存。此标识由门户维护，无需填进固件。RADIUS 仍按设备来源 IP、共享密钥和对应授权组鉴权。轮换密钥保留原 UUID。移除后重新接入须使用新 UUID，并将新密钥填入设备，重新核对管理员授权。

## 管理节点准备

支持 Debian 13 的 amd64 和 arm64 管理机。由 Docker 按本机架构选择 RADIUS 镜像。用 `docker inspect "$(docker compose -p cube-bmc-radius ps -aq radius)" --format '{{.Image}}' | xargs docker image inspect --format '{{.Architecture}}'` 核对实际架构。模拟客户端用于检查认证和角色回包，KVM 和虚拟介质仍需实体设备验收。

先在同一台管理机完成 [SSO](https://github.com/adm-cube-infra/SSO/blob/main/Deploy.md) 与 [Portal](https://github.com/adm-cube-infra/Portal/blob/main/Deploy.md) 部署，包括目录桥接与内部 HTTPS。使用包含 BMC 支持的 Portal。无需先接入计算节点。以下操作在管理机以 root 执行。

设备通过管理网向 RADIUS 发送 PAP 请求。仅在可信隔离网络或加密隧道内使用，限制 UDP 来源为登记的设备，禁止公网开放。经过路由器时只转发目的地址和端口，保留每台设备的源 IP。若全部请求显示成同一来源，先修正网络再接入。保留设备本地应急账号并验证可用。

```bash
set -eu
umask 077
cd /root/lab/src
git clone https://github.com/adm-cube-infra/BMC.git
cd BMC
cp config.example.yaml config.yaml
editor config.yaml
python3 install.py --check
docker inspect "$(docker compose -p auth ps -q server)" --format '{{.State.Status}}'
docker network inspect ldap_default >/dev/null
ss -lun 'sport = :1812'
python3 install.py
docker inspect "$(docker compose -p cube-bmc-radius ps -aq radius)" --format '{{.State.Status}}'
```

| 字段 | 填写方式 |
| --- | --- |
| server、port | 设备能到达的 IPv4 与 UDP 端口，门户显示这两个值 |
| listen、listen_port | 管理机本地 IPv4 和空闲 UDP 端口，默认 1812。存在端口转发时填转发目标 |
| authentik、ca_file | 管理机内部 HTTPS 地址和验证该地址的 CA 文件，证书需覆盖所填地址 |
| network、image | 使用能访问该入口的 Docker 网络和匹配 SSO 版本的 RADIUS 镜像。自定义网络或端口时同步修改检查命令 |

`--check` 只检查配置格式。首次安装会准备 authentik Outpost 和已停止的容器，此时 created 或 exited 均正常。安装器管理 /etc/cube-bmc 下的凭据，不要直接运行 bootstrap.py 或发布密钥。升级时保留 config.yaml 和门户模块密钥，在维护窗口更新仓库并重新运行安装器。

## 逐台接入

1. 超级管理员在「应用管理」打开「BMC 接入」，填写设备 IPv4，按需填写名称，生成 RADIUS 配置。等待同步完成。首台会启动监听，待确认时拒绝登录。
2. 使用本地管理员在设备开启 RADIUS，按门户显示填写服务器、端口、共享密钥，选择 PAP。核对管理员角色值 4、无权限值 0，按设备设置允许管理员使用 KVM 和虚拟介质。保存后回门户确认启用。每台设备单独生成密钥。
3. 给测试用户或角色分配该设备管理员权限，等待已生效。用新会话验证登录、KVM 和虚拟介质。另用未授权用户验证拒绝。撤权后重新登录应失败。已有会话须在设备端退出。
4. 移除前先验证本地账号，关闭设备上的 RADIUS 配置，再从门户移除。移除最后一台后容器停止。重新登记必须使用新密钥并重新授权。

## 故障核对

```bash
docker inspect "$(docker compose -p cube-bmc-radius ps -aq radius)" --format '{{.State.Status}}'
docker logs --tail 40 "$(docker compose -p cube-bmc-radius ps -aq radius)"
journalctl -u cube-policy -n 40 --no-pager
```

首台无法启动时检查 UDP 端口占用、网络、CA 和容器状态。设备超时先检查来源 IP 与共享密钥。明确拒绝时检查设备是否已确认、用户状态、角色和同步进度。不要把未脱敏的日志或配置附在公开问题中。

## 更换 RADIUS 共享密钥

先核对 BMC 本地应急登录。将目标实例置于维护并等待生效。按管理端实际看到的 RADIUS 来源 IPv4 登记，设备须保持稳定地址。每台设备使用独立来源。仅轮换凭据时点“轮换接入密钥”，从“接入配置”读取新密钥并手工填入 BMC。门户不写入硬件。核对地址、共享密钥、管理员映射和 KVM 后启用，分别验证允许及拒绝登录。旧共享密钥应失效。已有环境须更新 /usr/local/lib/cube-bmc/directory.py。

## RADIUS 地址变化

区分设备填写的服务器地址、管理机本地监听地址，以及 RADIUS 收到请求时看到的设备来源地址。每台设备只允许一个来源 IPv4，按 /32 匹配。接入前确认经过 NAT 后不同设备仍能区分。

| 变化 | 运维操作 |
|---|---|
| 仅计算节点操作系统网口换 IP | 独立 BMC 网口及路由不变时无需处理 |
| 管理机换 IP，设备直连 | 核对监听地址、防火墙及设备填写的服务器地址。设备来源不变时保留原来源规则 |
| 管理机换 IP，路由器 WAN 地址不变 | 将 UDP 1812 或实际配置的端口转发至新地址。核对源地址是否被转换 |
| BMC 网口地址或 NAT 后的来源发生变化 | 重新核对实际来源，旧 /32 不会跟随 DNS。当前按新来源重新登记，更新设备密钥并重新授权，先保留本地应急登录 |

## 管理节点容器命名

多台 BMC 共用 `cube-bmc-<Outpost UUID>-radius`。UUID 来自 authentik 的 Cube BMC Outpost，与单台设备的 UUID 分开保存。增删设备时容器名保持不变。Compose 项目仍为 `cube-bmc-radius`。

用项目和服务名定位容器，包含停止的实例。

```bash
docker compose -p auth ps -a
docker compose -p ldap ps -a
# 已安装 BMC 时执行
docker compose -p cube-bmc-radius ps -a
```
