---
translation_status: translated
---

# 架构 { #architecture }

下图展示了 TokenFlash 的整体架构。

![TokenFlash v2 架构](assets/tokenflash-v2-architecture.png)

下图详细展示了内部组件及其交互关系。

![TokenFlash v2 组件](assets/tokenflash-v2-components.png)

### Server { #server }

TokenFlash Server 包含以下组件：

- **API Server：** 提供 RESTful 接口，供客户端与系统交互，并负责身份认证和授权。
- **调度器：** 负责将模型实例分配给 Worker。
- **控制器：** 管理系统中的资源状态。例如，负责模型实例的发布和扩缩容，使其达到期望的副本数量。

### Worker { #worker }

TokenFlash Worker 包含以下组件：

- **TokenFlash Runtime：** 检测 GPU 设备，并与容器运行时交互以部署模型实例。
- **推理服务管理器：** 管理 Worker 上模型实例的生命周期。
- **指标导出器：** 导出模型实例及其性能指标。

### AI 网关 { #ai-gateway }

AI 网关处理来自客户端的 API 请求，根据请求的模型将流量路由到相应的模型实例。TokenFlash 使用 [Higress](https://github.com/alibaba/higress) 实现 API 路由和负载均衡。

网关定位为只位于推理数据路径上。Worker 控制面流量——注册、心跳、模型/实例 watch 以及 `tunnel` 模式的 WebSocket——由每个 Worker 发往 Server，但默认走的是 Server 的*外部* URL，在 Helm 上通常就是网关；让它绕开网关是一项配置工作，并非架构自带保证。不做这项配置，网关故障就会断开所有 Worker——参见 [Worker 直连 Server](installation/helm.md#connecting-workers-directly-to-the-server)。网关资源规划见 [Higress 网关资源配置](installation/helm.md#sizing-the-higress-gateway)。

### SQL 数据库 { #sql-database }

TokenFlash Server 连接 SQL 数据库以存储数据。TokenFlash 默认使用内置 PostgreSQL，也可配置外部数据库。兼容的数据库及已验证版本，请参阅[数据库要求](installation/requirements.md#database-requirements)。

### 推理服务 { #inference-server }

推理服务是执行推理任务的后端。TokenFlash 内置支持 [vLLM](https://github.com/vllm-project/vllm)、[SGLang](https://github.com/sgl-project/sglang)、[昇腾 MindIE](https://www.hiascend.com/en/software/mindie) 和 [VoxBox](https://github.com/tokenflash/vox-box)，也支持添加自定义推理后端。

### Ray { #ray }

[Ray](https://ray.io) 是一个分布式计算框架，TokenFlash 使用它运行分布式 vLLM。TokenFlash 按需启动 Ray 集群，以跨多个 Worker 运行分布式 vLLM。
