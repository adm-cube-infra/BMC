# Cube BMC

[推荐部署 · Cube Toolkit](https://github.com/adm-cube-infra/Toolkit/blob/main/docs/bmc.md) · [手动部署](Deploy.md) · [平台文档](https://github.com/adm-cube-infra/Docs)

设备更换共享密钥时，可以保留原实例及授权。每台设备单独核验。 详见[部署和维护指南](Deploy.md)。

[部署指南](Deploy.md) · 在 Cube Portal 中按设备管理带外管理权限。只需在管理节点安装一次，无需在服务器操作系统上安装代理。

同一管理端的设备共用一个 RADIUS 服务，每台设备保持独立的 UUID、来源 IP、密钥和授权。超级管理员登记 BMC 的 IPv4 地址，门户为每台设备生成独立的 RADIUS 配置。将配置保存到设备后，在门户确认启用，再给成员或角色分配这台设备的管理员权限。BMC 与计算节点分别授权。

需要从外网管理时，按设备填写公网入口并设置[独立外网授权](Deploy.md#外网访问)。IAM 超级管理员自动继承已启用设备的权限。普通成员需分别获得管理员和外网访问权限。

| 状态 | 新登录 |
| --- | --- |
| 首装、移除最后一台后 | 关闭本模块的 RADIUS 监听 |
| 已登记，尚未确认、维护或停用 | 拒绝 |
| 启用且账号有效、有对应授权 | 返回管理员角色 H=4 |
| 无授权或账号禁用 | 拒绝 |

设备本地账号和已经建立的管理会话由设备自身管理。请保留独立的应急管理员。部署前确认设备支持相同的 RADIUS 角色格式。

本地运行 `python3 -m unittest discover -v` 检查配置与生命周期逻辑，依赖 PyYAML。

## 验收边界

空白安装可通过 `docker inspect "$(docker compose -p cube-bmc-radius ps -aq radius)" --format '{{.State.Status}}'` 核对容器状态。没有登记设备时，容器可以处于 `created` 或停止状态，UDP 1812 不应由该模块监听。

接入第一台设备后，按设备核对来源地址与共享密钥。分别验证授权成员可登录、未授权成员被拒绝，以及撤权后新登录被拒绝。KVM 和虚拟介质需在设备上单独验证。移除最后一台后，再次检查监听状态。
