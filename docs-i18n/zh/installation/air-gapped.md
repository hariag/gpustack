# 离线安装 { #air-gapped-installation }

TokenFlash 支持在无法访问互联网的隔离（离线）环境中安装。

运行后，TokenFlash 会自行提供本套文档，见下文[文档](#documentation)。

## 前提条件 { #prerequisites }

### 驱动 { #driver }

确保系统已安装适合硬件的 GPU 驱动。

驱动兼容性详情见[安装要求](./requirements.md)。

### 容器运行环境 { #container-running-environment }

必须安装 [Docker](https://docs.docker.com/engine/install/)。

如果系统支持容器工具包，请按需安装和配置，例如 NVIDIA Container Toolkit、AMD ROCm Container Toolkit 等。

### 容器镜像 { #container-images }

在可访问源镜像仓库的机器上，通过 TokenFlash 命令行列出并下载部署所需的镜像，再将镜像包移入离线环境导入。

- `tokenflash copy-images`：将镜像从一个镜像仓库同步到另一个仓库
- `tokenflash save-images`：下载镜像并保存到本地
- `tokenflash load-images`：从本地镜像包导入镜像
- `tokenflash list-images`：显示当前版本的镜像清单

以下介绍这些 CLI 命令的使用方式。

- **复制镜像**

请使用已验证的服务端、工作节点和推理后端镜像。使用 [Docker Hub](https://hub.docker.com/) 或 [Quay.io](https://quay.io/) 时，复制前先核对发布方、镜像名和版本标签。

在可访问互联网的机器上，使用 TokenFlash 的 `copy-images` 命令将所需容器镜像转移到内部镜像仓库：

在联网主机上，将 `TOKENFLASH_IMAGE` 设为已验证的应用镜像，`TOKENFLASH_REGISTRY` 设为内部镜像仓库。若仓库需要认证，`TOKENFLASH_REGISTRY_ENV` 指向受保护的环境变量文件，文件内设置 `DESTINATION_USERNAME` 和 `DESTINATION_PASSWORD`。无需认证时可去掉环境文件参数。除 `save-images` 导出的包外，还需将应用镜像本身一并转移到离线主机。

```bash
sudo docker run --rm -it --entrypoint "" --env-file "${TOKENFLASH_REGISTRY_ENV:?}" "${TOKENFLASH_IMAGE:?}" \
    tokenflash copy-images \
    --destination "${TOKENFLASH_REGISTRY:?}"
```

如果访问 `Docker Hub` 较慢，且发布方已将相同版本同步到 `Quay.io`，可以把源仓库设为 `quay.io`。

```bash hl_lines="3"
sudo docker run --rm -it --entrypoint "" --env-file "${TOKENFLASH_REGISTRY_ENV:?}" "${TOKENFLASH_IMAGE:?}" \
    tokenflash copy-images \
    --source quay.io \
    --destination "${TOKENFLASH_REGISTRY:?}"
```

!!! note

    列出、导出和导入镜像包时使用同一版本。导入前先在离线主机上将 `TOKENFLASH_IMAGE` 设为本机已导入的应用镜像。

`copy-images` 的详细信息见 [CLI 参考](../cli-reference/copy-images.md)。

- **列出镜像**

如果无法直接访问内部镜像仓库，可以先拉取 `TOKENFLASH_IMAGE` 镜像，再使用 `list-images` 命令查看需要下载的镜像：

```bash
sudo docker run --rm -it --entrypoint "" \
    "${TOKENFLASH_IMAGE:?}" \
    tokenflash list-images
```

!!! note

    列出、导出和导入镜像包时使用同一版本。导入前先在离线主机上将 `TOKENFLASH_IMAGE` 设为本机已导入的应用镜像。

显示的镜像列表包含所有受支持的加速器、推理后端、版本和架构。如果只需要其中一部分，请参阅 [CLI 参考](../cli-reference/list-images.md)中的筛选选项。

- **复制和加载镜像**

如果目标环境为隔离环境或无法访问互联网，可以先在联网机器上下载所需镜像，再将其转移到离线环境并加载。

TokenFlash 提供 `save-images` 和 `load-images` 命令来完成此流程。

**保存镜像**

在可访问互联网的机器上运行以下命令，下载并打包所需镜像：

```bash
sudo docker run --rm -it --entrypoint "" \
 -v ./tokenflash-air-gapped:/tokenflash-air-gapped \
 --workdir /tokenflash-air-gapped \
 "${TOKENFLASH_IMAGE:?}" \
 tokenflash save-images \
 --platform linux/amd64 \
 --backend cuda \
 --backend-version 12.9 \
 --service vllm \
 --service-version 0.15.1 \
 --max-workers 3 \
 --max-retries 3
```

此命令根据指定的平台、后端和服务配置，下载所有所需容器镜像，并以本地镜像包形式保存到 `tokenflash-air-gapped` 目录。示例命令展示了如何使用筛选选项，仅下载部分镜像。

!!! note

    列出、导出和导入镜像包时使用同一版本。导入前先在离线主机上将 `TOKENFLASH_IMAGE` 设为本机已导入的应用镜像。

可以调整筛选条件，只下载需要的镜像。完整可用选项见 [CLI 参考](../cli-reference/save-images.md)。

下载完成后，使用合适的方式将生成的目录转移到隔离环境，例如 USB 存储设备或内部文件传输。

**加载镜像**

在目标机器上，将已保存镜像加载到本地容器运行时：

```bash
sudo docker run --rm -it --entrypoint "" \
    --volume /var/run/docker.sock:/var/run/docker.sock \
    --volume ./tokenflash-air-gapped:/tokenflash-air-gapped \
    --workdir /tokenflash-air-gapped \
    "${TOKENFLASH_IMAGE:?}" \
    tokenflash load-images \
    --platform linux/amd64 \
    --max-workers 3 \
    --max-retries 3 \
    /tokenflash-air-gapped
```

此命令将指定目录中的所有镜像包导入本地 Docker daemon，供 TokenFlash 使用。

!!! note

    列出、导出和导入镜像包时使用同一版本。导入前先在离线主机上将 `TOKENFLASH_IMAGE` 设为本机已导入的应用镜像。

`load-images` 的详细信息见 [CLI 参考](../cli-reference/load-images.md)。

### Helm 可选的 Higress 镜像 { #optional-higress-images-for-helm }

Promtail 和 Higress 内置的 Plugin 服务端默认处于禁用状态。如果在内置的 Higress chart 中启用了其中任一组件，请单独同步其镜像。TokenFlash 的 `copy-images` 和 `save-images` 命令不包含这些镜像，仅设置 `global.hub` 也不会改变它们，仍会从 Higress 公共仓库拉取。

- 将 `higress-registry.cn-hangzhou.cr.aliyuncs.com/higress/promtail:2.9.4`
  同步到 `myregistry.example.com/higress/promtail:2.9.4`。
- 将 `higress-registry.cn-hangzhou.cr.aliyuncs.com/higress/plugin-server:2.2.8`
  同步到 `myregistry.example.com/higress/plugin-server:2.2.8`。

在 Helm values 文件中添加所需组件的配置。以下示例同时启用了两者：

```yaml
global:
  hub: myregistry.example.com
higress-core:
  global:
    o11y:
      enabled: true
      promtail:
        image:
          repository: myregistry.example.com/higress/promtail
          tag: "2.9.4"
    enablePluginServer: true
  pluginServer:
    hub: myregistry.example.com
    tag: "2.2.8"
```

将 Promtail 的 `repository` 设置为完整的仓库路径，并单独指定 tag。对于 Plugin 服务端，使用默认镜像名时，chart 会在 `pluginServer.hub` 后追加 `/higress/plugin-server`。如果仓库需要认证，请为 Promtail 将拉取 Secret 添加到 `higress-core.gateway.imagePullSecrets`，为 Plugin 服务端添加到 `higress-core.pluginServer.imagePullSecrets`。

## 安装 { #installation }

将所需镜像准备到内部容器镜像仓库后，即可在离线环境中安装 TokenFlash。

```diff
 sudo docker run -d --name tokenflash \
     --restart unless-stopped \
     --stop-timeout 60 \
     -p 80:80 \
     --volume tokenflash-data:/var/lib/tokenflash \
     "${TOKENFLASH_IMAGE:?}" \
+    --system-default-container-registry "${TOKENFLASH_REGISTRY:?}"

```

### 从需要认证的镜像仓库拉取推理后端镜像 { #pulling-inference-backend-images-from-a-secure-registry }

如果内部容器镜像仓库需要身份认证，请在启动 TokenFlash 工作节点时设置以下环境变量，使其能够拉取运行镜像。

若拉取镜像需要认证，将 `TOKENFLASH_WORKER_ENV` 指向权限受限的环境变量文件，在其中配置 `TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY_USERNAME` 和 `TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY_PASSWORD`。启动工作节点容器时传入该文件。

```diff
 sudo docker run -d --name tokenflash \
     ...
+    --env-file "${TOKENFLASH_WORKER_ENV:?}" \
     "${TOKENFLASH_IMAGE:?}" \
     --system-default-container-registry "${TOKENFLASH_REGISTRY:?}"

```

### 从非默认命名空间拉取推理后端镜像 { #pulling-inference-backend-images-from-non-default-namespace }

如果内部容器镜像仓库使用的命名空间不是默认的 `tokenflash`，请在启动 TokenFlash 工作节点时设置以下环境变量，使其能够拉取运行镜像。

```diff
 sudo docker run -d --name tokenflash \
     ...
+    --env TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_NAMESPACE="${TOKENFLASH_NAMESPACE:?}" \
     "${TOKENFLASH_IMAGE:?}" \
     --system-default-container-registry "${TOKENFLASH_REGISTRY:?}"
```

对于通过 TokenFlash 集群管理的工作节点，也可以在集群的 [工作节点 Configuration YAML](../user-guide/cluster-management.md#worker-configuration-yaml) 中设置 `container_namespace`。该配置会同时作用于默认的工作节点、Runner 和 Runtime 镜像；除非工作节点镜像需要单独的仓库覆盖，否则无需再配置 `image_repo`。

设置 `container_namespace` 后，它也会作用于工作节点解析的其他默认 `tokenflash/*` 镜像，包括 `benchmark-runner` 和 Cache Service 镜像。请 mirror 实际工作负载所需的全部镜像。

## 文档 { #documentation }

TokenFlash 服务端内置本套文档，并通过 `/help/` 提供访问，因此离线环境无需访问在线文档站点：

```
http://<your_tokenflash_server>/help/
```

这些文档与在线站点的内容相同，版本对应构建服务端镜像时使用的版本，搜索功能也可离线使用。
