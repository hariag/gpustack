# 升级集群部署 { #upgrade-a-cluster-deployment }

将 `TOKENFLASH_IMAGE` 设为已构建或校验过的完整镜像引用，包含固定版本标签或摘要。先检查本地镜像，缺少时再拉取。服务端和工作节点使用相同版本。

TokenFlash 将工作节点组织为[集群](../user-guide/cluster-management.md)。本页介绍在 TokenFlash 服务端升级后，如何升级集群中的工作节点部署。

!!! note

    1. 先升级 TokenFlash **服务端**，见[通过 Docker 升级](docker.md)或[通过 Helm 升级](helm.md)，再升级集群部署。

    2. 将工作节点升级为与 TokenFlash 服务端 **相同的版本**。请勿将 `main`（dev）或候选发布（rc）工作节点镜像与稳定版 TokenFlash 服务端混用。

升级流程与集群最初的部署方式一致，参见[集群管理](../user-guide/cluster-management.md)：对于 Docker 集群，使用新镜像重新运行部署命令；对于 Kubernetes 集群，使用新镜像重新应用清单。

## Docker 集群 { #docker-cluster }

Docker 集群中的工作节点由集群 **添加节点** 步骤中的 `docker run` 命令启动，以容器形式运行。升级每个工作节点时，请拉取新镜像、移除旧容器，并使用与之前**相同的参数和数据卷**重新创建：

依次排空工作节点上的任务，按目标集群新生成的命令重建对应节点。保留节点名和数据卷，核对注册地址。失效的注册令牌需重新签发。以下命令只检查目标镜像，不停工作节点。

```bash
docker image inspect "${TOKENFLASH_IMAGE:?}" --format "{{.Id}}" || docker pull "${TOKENFLASH_IMAGE:?}"
```

!!! tip

    可以从 TokenFlash UI 获取目标版本的最新 `docker run` 命令：在 **集群** 页面打开集群的 **添加节点** 步骤，复制生成的 **启动命令**。

### 为现有 Docker 工作节点启用追踪 { #enable-tracing-on-existing-docker-workers }

当服务端启用内置 Tempo 时，升级后的 Docker 工作节点会自动通过需要认证的服务端 API 转发追踪数据，无需暴露 `4317` 端口。服务端与内置 Tempo 之间使用双向 TLS。

如需切换到外部接收端，先用 `TOKENFLASH_TRACE_OTLP_ENDPOINT=<server-reachable-host>:<port>` 重新创建服务端容器，并确保 `TOKENFLASH_TRACE_INGEST_URL` 未设置。然后用 `-e TOKENFLASH_TRACE_OTLP_ENDPOINT=<worker-reachable-host>:<port>` 重新创建各工作节点容器，保留原有工作节点名称和数据卷以维持其身份。

升级后重启现有模型实例，使其获得实例专属追踪凭据。

## Kubernetes 集群 { #kubernetes-cluster }

Kubernetes 集群中的工作节点部署为 DaemonSet，由 TokenFlash Operator 管理，来自集群注册时应用的清单。如需升级，请重新应用为新版本生成的清单：

1. 进入 **集群** 页面，找到要升级的 Kubernetes 集群。
2. 单击操作列的省略号按钮，然后选择 **注册集群**。
3. 按照步骤进入 **启动命令**，复制生成的命令。
4. 在已安装 `kubectl` 且 `kubeconfig` 配置为目标集群的环境中运行该命令。此操作重新应用更新后的清单，Operator 将工作节点 DaemonSet 滚动更新到新版本。

工作节点 Pod 达到 `Ready` 状态后，集群即运行新版本。

对于仅部署工作节点的 Helm release，请重新应用生成的注册配置，或将 `tracing.endpoint` 设为工作节点和推理容器均可访问的接收端地址。通过 `logging.endpoint` 单独配置日志上报。参见[配置 Helm](../user-guide/observability.md#configure-helm)。

## 云提供方集群 { #cloud-provider-cluster }

对于通过云提供方创建的集群，例如 DigitalOcean，每个工作节点由 cloud-init 初始化，将工作节点配置写入 `/var/lib/tokenflash/config.yaml`，并通过 `/opt/tokenflash-run-worker.sh` 启动 `tokenflash-worker` 容器。如需升级现有节点，请通过 SSH 登录，使用相同的配置和数据卷，以新镜像重新创建容器：

```bash
# SSH into the worker node, then:
NEW_IMAGE="${TOKENFLASH_IMAGE:?}"

set -e
docker image inspect "$NEW_IMAGE" >/dev/null || docker pull "$NEW_IMAGE"
docker stop -t 60 tokenflash-worker
docker rm tokenflash-worker

docker run -d --name tokenflash-worker \
  -e "TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_NAME=tokenflash-worker" \
  --restart=unless-stopped \
  --privileged \
  --network=host \
  -v /var/lib/tokenflash:/var/lib/tokenflash \
  -v /var/run/docker.sock:/var/run/docker.sock \
  "$NEW_IMAGE" \
  --config-file=/var/lib/tokenflash/config.yaml
```

!!! note

    为使**新创建**的节点，例如节点池 扩容新增的节点，也使用新版本，请同时在界面中更新集群镜像配置。参见[集群管理](../user-guide/cluster-management.md#operating-worker-pools)。
