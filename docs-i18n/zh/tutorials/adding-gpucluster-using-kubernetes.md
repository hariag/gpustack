---
translation_status: translated
---

# 使用 Kubernetes 添加 GPU 集群 { #adding-a-gpu-cluster-using-kubernetes }

TokenFlash 支持将 Kubernetes 集群添加为 GPU 集群。

## 准备工作 { #preparation }

在每个目标节点配置容器运行时，并在 Kubernetes 中注册相应的 RuntimeClass。下文以 K3s 为例。

## 创建 Kubernetes 集群 { #create-kubernetes-cluster }

请参考[注册 Kubernetes 集群](../user-guide/cluster-management.md#register-kubernetes-cluster)的步骤。

展开**高级选项**，保存前核对以下配置。

| 配置项 | 核对要点 |
| --- | --- |
| 命名空间 | 留空时使用 `tokenflash-system`。 |
| 数据卷 | 首个卷的名称固定为 `tokenflash-data-dir`，容器内读写挂载路径固定为 `/var/lib/tokenflash`。 |
| 主机路径 | 每个工作节点的默认路径为 `/var/lib/tokenflash`。如已有数据存放在其他位置，请填写实际路径。创建空目录不会迁移已有文件。 |
| 镜像仓库 | 私有镜像请添加拉取凭证。指定默认容器镜像仓库时，确保每个节点都能访问。 |
| 节点选择器 | 按目标节点上的标签限定工作节点的调度范围。没有节点匹配时，工作负载将无法调度。 |

点击 **保存** 创建集群。

创建 `Kubernetes` 集群后，在 **选择硬件类型** 中选择一种或多种硬件类型。纯 CPU 集群请选择 `CPU Node`。

![选择 NVIDIA GPU 厂商](../assets/tutorials/adding-gpucluster-using-kubernetes/nvidia-gpu-vendor.png)

点击 **下一步** 获取环境检查脚本，验证集群是否满足注册条件。在安装了 k3s 的主机上运行脚本。

![检查 Kubernetes 环境](../assets/tutorials/adding-gpucluster-using-kubernetes/check-environment.png)

请注意，Kubernetes 中的 `runtimeclass` 资源只是一条数据记录，并不代表每个节点上的容器运行时都已正确配置。必须配置好所选 GPU 厂商对应的容器运行时，否则工作节点无法启动。

复制 **运行指令** 步骤中的脚本，在安装了 k3s 的主机上运行。

![运行集群注册命令](../assets/tutorials/adding-gpucluster-using-kubernetes/run-command.png)

## 等待工作节点创建完成 { #waiting-for-workers-to-be-provisioned }

将清单应用到 Kubernetes 集群后，等待工作节点出现在 **工作节点** 页面中。

工作节点进入 `Ready` 状态后，即可在其上部署模型。
