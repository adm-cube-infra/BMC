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

1. 超级管理员在「应用管理」打开「BMC 接入」，填写内网 HTTPS 域名和可选的外网 HTTPS 域名。核对管理机解析的唯一 IPv4 与设备的 RADIUS 来源一致。按需填写名称，生成 RADIUS 配置。等待同步完成。首台会启动监听，待确认时拒绝登录。
2. 使用本地管理员在设备开启 RADIUS，按门户显示填写服务器、端口、共享密钥，选择 PAP。核对操作员值 3、管理员值 4、无权限值 0，按需设置设备的 KVM 和虚拟介质共享开关。保存后回门户确认启用。每台设备单独生成密钥。
3. 给测试用户或角色分配该设备操作员或管理员权限，等待已生效。用新会话验证登录、KVM 和虚拟介质。另用未授权用户验证拒绝。撤权后重新登录应失败。已有会话须在设备端退出。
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

### 按设备选择角色

| 目标 | 操作员 | 管理员 | 新登录结果 |
|---|---|---|---|
| 默认无权 | 继承且未获授权 | 继承且未获授权 | 拒绝认证 |
| 日常运维 | 允许 | 继承且未获授权，或明确拒绝 | `H=3` |
| 完整管理 | 继承且未被拒绝，或允许 | 允许 | `H=4` |
| 管理员降为操作员 | 允许 | 拒绝 | `H=3` |

管理员自动包含登录资格。对普通成员明确拒绝操作员会阻止该设备登录，单独允许外网也无法绕过。只撤销管理员时，若没有其他操作员授权，登录也会被拒绝。用户可继承角色，提交前检查最终生效预览。IAM 超级管理员自动获得已启用设备的管理员权限，仍受全局强制策略和账号状态约束。

只分配操作员与管理员。设备端决定电源、KVM 和虚拟介质能力。若固件对所有 RADIUS 用户共用 KVM 和虚拟介质开关，两种角色会同时受影响。只向可信运维人员开放，不能将操作员当作只读用户。降级、禁用和撤权后须用新会话验证，已有连接由固件管理。

早期仅支持管理员的登记保持原权限。若门户仍只显示管理员，先验证本地应急登录，记录原授权并停用设备端 RADIUS，再停用、注销旧实例并重新登记。新 UUID、密钥、权限及外网声明均须重新配置。

## 外网访问

内网可直接访问设备。外网浏览器先通过 Cloudflare Access，再由 Tunnel 和 Nginx 转发到设备登录页。设备仍通过管理网向 RADIUS 发起认证，禁止向公网发布 UDP 1812。

1. 在门户登记时为每台设备填写独立的 HTTPS 公网入口。在「手动接入配置」中读取该设备的 Access 声明。新设备默认独立授权，未填公网入口时默认关闭外网。
2. 按 [Portal 部署指南](https://github.com/adm-cube-infra/Portal/blob/main/Deploy.md#bmc-独立外网授权)配置 Cube ID 身份源，将每台设备的声明加入自定义声明列表。每个域名建立单独的自托管应用。只允许该身份源中当前设备的声明值为 `allow` 的用户。核对应用受众、证书校验和 WebSocket 转发后再发布 DNS。
3. 在用户或角色的对应设备下分配「操作员」或「管理员」，并允许「外网访问」。只授予设备角色时可从内网登录。仅授予外网访问不会授予管理员身份。IAM 超级管理员自动继承已启用设备的管理员和已开通的外网权限，仍受账号状态和全局策略约束。
4. 验收时给同一用户两台设备的管理员权限，仅允许第一台外网访问。分别确认内网均可登录，公网仅第一台可用。互换外网权限，用全新浏览器会话复测。再撤销第二台的全部设备权限，确认该设备新的 RADIUS 登录被拒绝。
5. 撤权影响后续认证。已签发的 Access 会话可能继续有效，主动撤销 Access 会话也不保证断开现有 WebSocket。设备本地会话、KVM 和虚拟介质需在设备端处理。

### 已登记设备的内网链接

旧链接为 IP 时，在应用管理找到该设备，点击「修改内网入口」，填写指向原设备地址的 HTTPS 域名。UUID、权限、共享密钥和公网入口保持不变。此操作不更换设备来源地址。反向代理场景须确保管理机解析到实际 RADIUS 来源，用户浏览器能通过域名访问 HTTPS 入口。

### 登记后策略一直等待

管理机在登记时把网页入口保存为 HTTPS 域名，并把唯一解析结果保存为 `radiusIp`。目录同步分别校验两者。RADIUS 仍只接受这个 IPv4 的 `/32`，自定义网页端口不会改变 RADIUS 来源。

如果旧版在首次登记时抛出 `PermissionError`，先核对设备域名和管理机解析结果。手工部署可备份并更新管理机 `/usr/local/lib/cube-bmc/directory.py`，由下一次目录同步重新加载。确认原策略版本收齐回执，RADIUS 服务健康，再用设备测试授权和拒绝。无需删除设备、修改数据库或重新分配权限。
