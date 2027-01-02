---
translation_status: translated
---

# 使用 DigitalOcean 添加 GPU 集群 { #adding-a-gpu-cluster-using-digitalocean }

创建集群时，TokenFlash 可以通过 DigitalOcean 创建工作节点，并将其加入 TokenFlash 集群。

## 准备工作 { #preparation }

注册 DigitalOcean 账号，并在 API 页面创建 Personal Access Token。

> 请使用专用令牌，按需授予 API 权限。删除工作节点还需要删除关联资源的权限。启用自动创建前，请核对 [DigitalOcean API 文档](https://docs.digitalocean.com/products/droplets/reference/api/droplets/)。

启动 TokenFlash 服务端时需要指定 `--server-external-url`。Droplet 创建并启动工作节点后，该参数用于配置工作节点的 `--server-url`。如果 TokenFlash 服务端位于代理后方，请填写代理地址，确保公网中的 Droplet 启动后能够通过该地址访问 TokenFlash 服务端 API。

## 创建 DigitalOcean 集群 { #create-digitalocean-cluster }

请参考[创建 DigitalOcean 集群](../user-guide/cluster-management.md#creating-digitalocean-cluster)的步骤。

### 创建云凭证 { #create-cloud-credential }

在 **云凭证** 页面创建 DigitalOcean 云凭证。

### 使用云凭证创建集群 { #create-cluster-with-cloud-credential }

在创建集群页面，将 **云环境** 设为 `DigitalOcean`：

![选择云提供方](../assets/tutorials/adding-gpucluster-using-digitalocean/select-cloud-provider.png)

输入名称，选择刚创建的云凭证，并选择支持 GPU Droplet 的区域。

![选择区域](../assets/tutorials/adding-gpucluster-using-digitalocean/select-region.png)

点击 **下一步**，为集群创建节点池。

### 创建节点池 { #create-worker-pool }

按需填写 **名称**、**副本数** 和 **批大小**，然后选择节点池 的 **实例类型**，即 DigitalOcean 中的 Droplet 规格。

![选择实例类型](../assets/tutorials/adding-gpucluster-using-digitalocean/select-instance-type.png)

接着选择 **操作系统镜像**。

![选择操作系统镜像](../assets/tutorials/adding-gpucluster-using-digitalocean/select-os-image.png)

目前仅支持 NVIDIA 系列 GPU Droplet，因为 AMD GPU Droplet 经常不可用。仅支持基于 Debian 的操作系统。

- 推荐使用 Nvidia AI/ML Ready：基于 Ubuntu 22.04，已预装驱动、CUDA 和 container-toolkit，无需额外软件包。
- 对于 Debian 发行版，cloud-init 会安装 `nvidia-open` 驱动、CUDA 12.8 和 nvidia-container-toolkit 1.17.8-1。
- 对于 Ubuntu 发行版，cloud-init 会安装 `nvidia-driver-570` 驱动、CUDA 12.8 和 nvidia-container-toolkit 1.17.8-1。

节点池 支持通过标签和卷配置工作节点。创建并挂载到 Droplet 的卷不会自动挂载进工作节点容器；可按需修改 `/opt/tokenflash-run-worker.sh` 中的工作节点启动脚本来挂载卷。

配置完成后点击 **保存**。

## 等待工作节点创建完成 { #waiting-for-workers-to-be-provisioned }

保存集群后，进入 **工作节点** 页面查看 DigitalOcean 工作节点的创建进度。

创建流程包括：

1. 创建 SSH 密钥。
2. 使用该 SSH 密钥创建 Droplet。
3. 等待 Droplet 启动。
4. 等待分配公网 IP。
5. 创建卷并挂载到 Droplet。
6. 工作节点进入 `Initialized` 状态，等待工作节点容器启动并连接 TokenFlash 服务端。

工作节点进入 `Ready` 状态后，即可在其上部署模型。

## 安全缩容 DigitalOcean 工作节点 { #safely-scale-down-digitalocean-workers }

!!! warning

    删除受管工作节点时，系统会请求永久删除对应的 Droplet 及其关联资源。请先在 DigitalOcean 中核对关联卷、快照和预留 IP，将需保留的数据迁出或备份到不受影响的位置。操作后请在 DigitalOcean 中确认删除结果。

不再需要 DigitalOcean 工作节点时，按以下步骤安全销毁 Droplet：

- 把节点池的副本数设为**要保留的节点数**。例如从 5 台减到 3 台，填 3。此步骤不会自动删除节点。
- 确认待删除工作节点上没有已部署的模型实例。
- 按需删除工作节点，对应 Droplet 也会随之删除。
