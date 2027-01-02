---
translation_status: translated
---

# 常见问题 { #faq }

## 支持矩阵 { #support-matrix }

### 异构集群支持 { #hybrid-cluster-support }

TokenFlash 支持由 NVIDIA、AMD、昇腾 NPU、海光 DCU、平头哥 PPU、沐曦、摩尔线程、天数智芯、寒武纪、Intel GPU 和登临 GPU 组成的异构集群，同时支持 AMD64 和 ARM64 架构。

### 分布式推理支持 { #distributed-inference-support }

**单节点多 GPU**

- [x] vLLM
- [x] SGLang
- [x] MindIE

**多节点多 GPU**

- [x] vLLM
- [x] SGLang
- [x] MindIE

!!! tip

    相关文档：

    **vLLM**：[分布式推理与服务](https://docs.vllm.ai/en/latest/serving/parallelism_scaling/)

    **SGLang**：[多节点部署](https://docs.sglang.io/references/multi_node_deployment/multi_node_index.html)

    **MindIE**：[多节点推理](https://www.hiascend.com/document/detail/zh/mindie/20RC2/envdeployment/instg/mindie_instg_0027.html)

## 安装 { #installation }

### 如何修改注册的工作节点名称？ { #how-can-i-change-the-registered-worker-name }

在工作节点启动参数中用 `--worker-name` 指定唯一名称，也可在[配置文件](cli-reference/start.md#config-file)中设置 `worker_name`。请保留原有数据卷和注册配置，节点重新连接后核对显示名称。

```yaml
worker_name: inference-worker-01
```

### 如何修改注册的工作节点 IP？ { #how-can-i-change-the-registered-worker-ip }

默认自动检测地址。需要指定时，可使用 `--worker-ip` 或下列工作节点配置字段。请将示例替换为本机实际拥有的地址，变更后验证连通性。

```yaml
worker_ip: 192.0.2.15
```

### TokenFlash 的数据存储在哪里？ { #where-are-tokenflashs-data-stored }

默认容器数据目录为 `/var/lib/tokenflash`。宿主机上的位置取决于挂载配置。使用 Docker 时，可查看实际容器挂载。请将 `tokenflash-server` 替换为运行中的容器名。

```bash
docker inspect --format '{{range .Mounts}}{{println .Source "->" .Destination}}{{end}}' tokenflash-server
```

在[创建 Kubernetes 集群](user-guide/cluster-management.md)的高级配置中，保留卷 `tokenflash-data-dir` 固定挂载到容器内的 `/var/lib/tokenflash`，主机路径默认也是 `/var/lib/tokenflash`。修改主机路径或迁移已有节点前，请逐节点备份、复制并核验原数据。切换到空目录不会自动迁移数据。

### 模型文件存储在哪里？ { #where-are-model-files-stored }

下载的模型保存在工作节点的缓存目录中。使用默认数据目录时，容器内路径为 `/var/lib/tokenflash/cache`。实际位置请核对节点挂载和 `--cache-dir`。从本地路径部署的模型直接使用所选文件。修改挂载前，请备份并核验已有缓存。

### 可以在同一台宿主机上运行多个 TokenFlash 工作节点吗？ { #can-i-run-multiple-tokenflash-workers-on-the-same-host }

不可以。TokenFlash 每台宿主机仅支持运行一个工作节点（每个 Docker daemon 或 Kubernetes 节点一个）。在同一台宿主机上运行多个工作节点（包括在启用 `--enable-worker` 的服务端同机再启动独立工作节点）不受支持，并会导致冲突：

- **孤儿工作负载清理**：每个工作节点会清理宿主机上未分配给自身的 runtime 工作负载，可能会删除另一个工作节点上正在运行的模型容器。
- **资源重复统计**：每个工作节点都会上报宿主机的 GPU、CPU、内存和磁盘，导致调度器对共享硬件超额分配。
- **端口冲突**：端口预留仅在单个工作节点进程内生效，共享宿主机网络的工作节点会在服务端口、Ray 端口及推理引擎端口上发生冲突。

如需在同一台机器上运行服务端和独立工作节点，请在不启用 `--enable-worker` 的情况下启动服务端，再运行单个独立工作节点。如需指定宿主机上的特定 GPU，请运行单个工作节点，并在部署模型时手动选择 GPU。

!!! note

    仅限测试用途：可在每个工作节点上设置较大的 `TOKENFLASH_WORKER_ORPHAN_WORKLOAD_CLEANUP_GRACE_PERIOD`（例如 `99999`）以延迟自动孤儿清理，同时分别指定独立的数据目录、端口和 `TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_NAME`。超过该宽限期的工作负载仍会被删除，且该配置不适用于生产环境。

---

## 模型管理 { #managing-models }

### 如何从 Hugging Face 部署模型？ { #how-can-i-deploy-the-model-from-hugging-face }

服务端和目标工作节点都需要能够访问模型源。使用可信镜像站时，请在两端设置 `HF_ENDPOINT`。在隔离网络中，已有模型文件可以直接从本地路径部署。

```bash
export HF_ENDPOINT=https://models.example.org
```

---

### 如何从本地路径部署模型？ { #how-can-i-deploy-the-model-from-local-path }

从本地路径部署模型时，确保目标工作节点能够访问模型路径。

如果模型存储在特定工作节点上，可使用工作节点选择器将模型部署到该工作节点。

也可以在多个节点上挂载共享存储。

模型文件也必须挂载到容器内，且宿主机目录路径与容器内挂载路径必须相同。

从本地路径部署 Safetensors 模型时，路径**必须指向模型目录的绝对路径，该目录包含 `*.safetensors`、`config.json` 等文件**。

从本地路径部署 GGUF 模型时，路径**必须指向 `.gguf` 文件的绝对路径**。对于分片模型文件，使用第一个 `.gguf` 文件（00001）的绝对路径。

---

### 模型一直处于 `Pending` 状态怎么办？ { #what-should-i-do-if-the-model-is-stuck-in-pending-state }

1. 查看 `Pending` 旁的原因。确认工作节点已就绪，满足选择条件，并有足够数量的兼容 GPU。核对其他部署预留的资源，包括仍在下载模型的实例。
2. 逐张检查**所选 GPU** 的可用显存是否满足预留比例。例如，未另行指定时，TokenFlash 的 vLLM 调度选择器按 `--gpu-memory-utilization` 为 90% 计算。显存充足仍可能受其他调度条件限制。
3. 对于未启用卸载或适配器的常规大语言模型，可按权重大小（GiB）乘以 1.2 再加 2 GiB 粗估显存。请结合实际部署预览和引擎日志判断。

确认模型能在较少的预留显存中运行后，再到**高级 > 后端参数**调整 `--gpu-memory-utilization`。如日志出现 `CUDA: out of memory`，可增加可用显存、选用更小的模型或缩短上下文。vLLM 使用 `--max-model-len`，SGLang 使用 `--context-length`。输入和输出共同占用上下文。vLLM 的 `--enforce-eager` 可减少计算图对显存的占用，但可能降低性能。详见[内置推理后端](user-guide/built-in-inference-backends.md)。

---

### 模型一直处于 `Scheduled` 状态怎么办？ { #what-should-i-do-if-the-model-is-stuck-in-scheduled-state }

先从[工作节点日志](troubleshooting.md#view-tokenflash-logs)核对分配到的节点、镜像拉取和模型挂载情况。若确需重启节点，请先确认对其他运行中部署的影响。

### 模型一直处于 `Error` 状态怎么办？ { #what-should-i-do-if-the-model-is-stuck-in-error-state }

将鼠标悬停在 `Error` 状态上查看原因。如果有 **查看更多** 按钮，点击后查看模型日志中的错误信息并分析原因。

### 基于官方 vLLM 镜像的自定义后端版本使用 `PYPI_PACKAGES_INSTALL` 后，为什么模型无法启动？ { #why-does-the-model-fail-to-start-when-using-a-custom-backend-version-based-on-the-official-vllm-image-with-pypi_packages_install }

使用基于官方 vLLM 镜像的自定义后端版本部署模型时，如果通过 `PYPI_PACKAGES_INSTALL` 安装额外 Python 包，模型可能无法启动。

可能出现类似以下错误：
```bash
/tokenflash-command-xxxxxxxx: 40: /path/to/your_model: Permission denied
```

原因是容器通过自定义命令启动，而不是使用镜像的默认入口点。

在 `Inference Backends` → `vLLM` → **编辑** → **版本配置** 中，编辑相应版本，将 Override Image Entrypoint 设置为：
```bash
vllm serve
```

### 为什么删除模型后没有释放磁盘空间？ { #why-doesnt-deleting-a-model-free-up-disk-space }

这是为了避免再次部署时重新下载模型。需要在 **模型文件** 中手动清理。

---

## 使用模型 { #using-models }

### 如何解决错误：At most 1 image(s) may be provided in one request？ { #how-can-i-resolve-the-error-at-most-1-images-may-be-provided-in-one-request }

这是 vLLM 的限制。可根据需要，在 `Edit Model → Advanced → Backend Parameters` 中调整 `--limit-mm-per-prompt` 参数。例如，`--limit-mm-per-prompt={"image": 4}` 表示每次推理请求最多支持 4 张图片，详情请参阅[相关说明](https://docs.vllm.ai/en/latest/configuration/engine_args/#-limit-mm-per-prompt)。

---

## 管理 TokenFlash { #managing-tokenflash }

### 如何通过代理使用 TokenFlash？ { #how-do-i-use-tokenflash-behind-a-proxy }

在需要代理的服务端和工作节点设置代理环境变量。请替换示例主机名，按环境将内部服务、集群域名和本地端点加入 `NO_PROXY`。若代理需要认证，请通过密钥管理工具注入代理地址。

```bash
export HTTPS_PROXY=http://proxy.example.org:3128
export HTTP_PROXY=http://proxy.example.org:3128
export NO_PROXY=localhost,127.0.0.1,::1,.svc,.cluster.local
```
