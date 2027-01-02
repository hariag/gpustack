---
translation_status: translated
---

# 从 v0.7 及更早版本迁移到 v2 { #migrating-from-v07-and-earlier-versions-to-v2 }

!!! note

    本页适用于 v0.7 及更早版本。若已在 `rc1` 上使用 PostgreSQL，请按发行源码中的 `pack/UPGRADE.md` 升级。将备份恢复到隔离数据库，注入该副本的 `TOKENFLASH_DATABASE_URL`，将 `SOURCE_NAMESPACE` 设为原产品的小写前缀，执行以下只读清点命令。退出码为 1 且输出 JSON 报告时，表示仍有匹配项。如果命令报错，请先排查。

```bash
python -m tokenflash.cmd.namespace --source "$SOURCE_NAMESPACE" --check
```

Kubernetes 集群需核对卷 `tokenflash-data-dir`、容器路径 `/var/lib/tokenflash` 和各节点的实际主机挂载。从原默认目录复制数据并逐台核验后，才可在迁移命令中添加 `--k8s-data-ready`。该参数不会复制数据。请保留自定义主机路径。

## 迁移前准备 { #before-migration }

### 不兼容变更 { #breaking-changes }

#### 1. 移除 Ollama 模型来源（自 v0.7.x 起） { #1-removal-of-ollama-model-source-since-v07x }

- **变更：** 从 0.7 版本起，TokenFlash 不再支持 `ollama` 模型来源。
- **影响：** 升级过程中不会保留来源为 `ollama` 的模型、模型文件和模型实例。
- **所需操作：** 如果从 v0.7 之前的版本升级，且当前部署了来自 `ollama` 的模型，必须在升级前手动迁移这些模型。\
  建议使用以下受支持的来源重新部署受影响的模型：
    - Hugging Face
    - ModelScope
    - 本地路径

    可在开始升级之前，通过 **TokenFlash UI** 重新部署模型以完成迁移。

### 备份数据 { #backup-your-data }

停止写入，备份数据库、数据卷、配置和模型文件。升级前先演练恢复，保留配套的原数据库、镜像和卷以便回退。请核对[安装要求](./installation/requirements.md)，并在相应主机上确认 Docker 和加速器运行时可用。

## 迁移步骤 { #migration-steps }

### 确认旧数据目录 { #identify-your-legacy-data-directory }

检查原容器挂载与启动参数，参见[数据位置](faq.md#where-are-tokenflashs-data-stored)。将 `MIGRATION_COPY` 设为主机上可写的演练副本绝对路径。只授予必要的服务账号访问副本的权限，请勿扩大父目录的访问权限。

### 使用 Docker 迁移服务端 { #migrate-server-using-docker }

将 `TOKENFLASH_IMAGE` 设为已核验的本地镜像完整地址，包含固定标签或摘要。服务端和工作节点使用同一版本。

#### 内置数据库迁移（SQLite → PostgreSQL） { #embedded-database-migration-sqlite-postgresql }

以下步骤仅适用于已停止写入的 SQLite 快照。请保留 `database.db` 及其对应的 WAL 文件。命令在隔离环境中启动服务端并初始化新的 PostgreSQL 目标库。副本中不能已有 PostgreSQL 数据目录或迁移完成标记。

```bash
(
  set -eu
  test -s "$MIGRATION_COPY/database.db"
  for path in postgresql/data postgres/data run/state_migration_done run/migration_done; do
    test ! -e "$MIGRATION_COPY/$path" || exit 1
  done
  docker run -d --name tokenflash-migration-preview --network none --pull=never \
    --mount "type=bind,src=$MIGRATION_COPY,dst=/var/lib/tokenflash" \
    --env TOKENFLASH_DATA_MIGRATION=true \
    "$TOKENFLASH_IMAGE" --disable-worker --gateway-mode disabled \
    --disable-builtin-observability
)
```

检查容器日志，确认副本中存在 `run/state_migration_done`，对照原库核验账号、部署和用量。后续启动时移除 `TOKENFLASH_DATA_MIGRATION`。失败时先查明原因，再使用新副本重试。不要删除已有数据库或标记来强制重试。

#### 外部数据库迁移 { #external-database-migration }

将备份恢复到独立数据库，通过 `TOKENFLASH_DATABASE_URL` 注入副本的连接地址，不设置 `TOKENFLASH_DATA_MIGRATION`。隔离服务端只允许连接测试库。核对结构版本和各表记录数后再安排切换。

### 使用 Docker 迁移工作节点 { #migrate-workers-using-docker }

先迁移一台 Linux 测试工作节点。在升级后的控制台为目标集群生成注册命令，核对服务端地址、注册凭据、挂载和运行时。使用工作节点数据的独立副本。确认节点上线并能加载测试模型后，再迁移其他节点。

### 其他 GPU 架构 { #other-gpu-architectures }

请按主机核对[加速器运行时要求](./installation/requirements.md#accelerator-runtime-requirements)，根据实际加速器和驱动选择对应的设备映射和容器运行时。

### 重建模型实例 { #recreating-model-instances }

若实例长时间停留在 `Starting`，请先检查工作节点日志、模型路径、镜像可用性和剩余内存。问题解决后先重建一个受影响的实例，发送测试请求验证，再处理其余实例。

### 从 llama-box 迁移 { #migration-from-llama-box }

如果此前使用 llama-box 推理后端，请注意自 v2.0.0 起不再支持 llama-box。请通过自定义推理后端使用 llama.cpp 替代。

1. 在推理后端页面创建 `llama.cpp` 自定义后端。llama.cpp 的配置请参阅[相关文档](./user-guide/inference-backend-management.md#enable-community-inference-backend)。
2. 进入部署页面，修改原本使用 llama-box 启动的模型，将后端改为 llama.cpp。
3. 保存后重建模型实例。

!!! Note

    自定义推理后端目前不支持跨多个工作节点的分布式推理。

### 从自定义后端版本迁移 { #migration-from-custom-backend-versions }

如果在 v2.0.0 之前使用自定义后端版本，请注意这些版本依赖 Python 虚拟环境，而从 v2.0.0 起**不再支持**这种方式。所有推理后端现在都在容器环境中运行。

如需继续使用模型，必须通过以下一种方式**重新创建模型**：

**方案 1 - 使用内置后端版本：**

TokenFlash v2.0.0+ 提供多个预配置的内置推理后端版本。重新创建模型部署，并选择最符合模型要求的内置后端版本。

**方案 2 - 向内置后端添加自定义版本：**

如果内置版本均无法满足需求，可通过添加自定义版本扩展内置推理后端。详细步骤请参阅：[向内置 vLLM 推理后端添加自定义版本](user-guide/inference-backend-management.md#example-add-a-custom-version-to-the-built-in-vllm-inference-backend)。
