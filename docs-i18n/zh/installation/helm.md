# 通过 Helm 安装 { #installation-via-helm }

从 v2.2.0 起，可以使用官方 Helm Chart 在 Kubernetes 上部署 TokenFlash，并使用集群内 [Higress](https://higress.io/) API 网关。

!!! note

    使用 Higress 在 Kubernetes 上部署 TokenFlash 目前属于**实验性**功能。继续之前，请查看[限制](#limitations)。

## 前提条件 { #prerequisites }

| 组件 | 版本 |
| ---------- | ---------- |
| Helm       | >= v3.18.4 |
| Kubernetes | >= v1.30.0 |
| TokenFlash   | >= v2.2.0  |

此外：

- 集群必须配置默认 `StorageClass`，用于 TokenFlash 服务端数据卷，k3s 中默认为 `local-path`。也可以设置 `server.dataVolume.hostPath`，使用主机路径卷代替 PVC。
- 对于 GPU 工作节点，确保节点已安装相应 GPU 驱动和容器工具包，见[安装要求](./requirements.md)；同时安装 [Node Feature Discovery（NFD）](https://kubernetes-sigs.github.io/node-feature-discovery/)，为 GPU 节点添加标签。

## 限制 { #limitations }

- 服务端默认以单副本 `StatefulSet` 运行。将 `server.replicas` 设为大于 1 的值前，先配置 `server.externalDatabaseURL`。所有副本须共用同一外部数据库，默认反亲和性规则要求各副本分布在不同节点上。
- 服务端的 `tokenflash-data-dir` 卷默认使用 PVC。工作节点默认使用主机路径 `/var/lib/tokenflash`，容器内固定挂载到 `/var/lib/tokenflash`。升级前请确认目标存储中已有原数据。自动创建空目录不会迁移原文件。
- 默认使用内置的内嵌 `PostgreSQL` 数据库。生产环境建议通过 `server.externalDatabaseURL` 指定外部数据库。
- Higress 插件由与 TokenFlash 一同安装的专用 Deployment 提供，默认运行在 TokenFlash server 镜像上，使插件模块与 server 版本保持一致。Higress 网关重启时会从此服务下载插件；如果该服务不可用，网关会等待插件可访问后才能启动。每个网关副本在启动时会同时从该服务下载每一个插件模块，因此该服务的资源（`higressPlugins.resources`）必须能承载这一突发负载：若某次下载未能在网关 agent 的超时时间内完成，该网关 Pod 将一直处于未就绪状态，直到被重启。
- 内置 `higress-core` 子 Chart 会将 Higress 部署为集群的 Ingress Controller。如果已有其他 Ingress Controller，请设置 `higress-core.enabled=false`，并将 `gateway.ingressClassname` 指向已有 Higress 实例。

## 安装 k3s（可选） { #install-k3s-optional }

以下步骤以 k3s 作为 Kubernetes 发行版示例。其他符合 CNCF 标准的发行版，如 RKE2、基于 kubeadm 的集群或托管云 Kubernetes，只要满足上述版本要求，也可以使用。

安装 k3s 时禁用 Traefik，因为将使用 Higress 作为 Ingress Controller。高可用 k3s 集群的配置见 [k3s 文档](https://docs.k3s.io/datastore/ha)。

```bash
curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION=v1.30.11+k3s1 INSTALL_K3S_EXEC="--disable=traefik" sh -
```

验证安装：

```bash
kubectl version
```

## 使用 Helm 安装 TokenFlash { #install-tokenflash-with-helm }

使用本版本随附的 Chart。从仓库根目录进入 `charts/`。将 `TOKENFLASH_REGISTRY` 设为镜像仓库主机，将 `TOKENFLASH_IMAGE_TAG` 设为已核验的镜像标签。下文示例使用该仓库下的 `tokenflash` 命名空间。

使用已有 Higress 时，请将 `HIGRESS_INGRESS_CLASS` 设为实际的 IngressClass 名称。每次只选一种安装示例。升级已安装的发行版前，请先核对现有配置。连接外部数据库时，`TOKENFLASH_DB_URL_FILE` 指向受保护的单行连接串文件，末尾不要换行。使用私有镜像仓库时，`TOKENFLASH_PULL_VALUES` 指向受保护的凭据配置文件。

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace
```

!!! note

    Release 名称特意使用 `tokenflash-server` 而非 `tokenflash`：通过 **注册集群** 将 server 所在集群注册为 worker 时，会在同一 `tokenflash-system` 命名空间中安装一个名称固定为 `tokenflash` 的 worker-only Helm release。为 server release 使用不同的名称可以避免该冲突，因此后续在同命名空间注册集群、升级 worker 都没有 release 名冲突风险。已有安装若 release 名为 `tokenflash` 仍可继续使用；仅在使用上述名称安装时才执行 `helm upgrade tokenflash-server …`。

    以上前提是默认的 `worker.enabled=false`。如果在 server release 上启用 Chart 管理的 worker（`worker.enabled=true`），server release 也会渲染一组固定名称的对象——`worker-config` ConfigMap、`worker` Service 和 `registration-token` Secret——此时注册同一命名空间会被 bootstrap 预检拒绝（且注册 manifest 在预检之前就已替换 server Pod 读取的 `registration-token` Secret）。在这种情况下，请将集群注册到其他命名空间。

如需切换版本，请检出相应源码，同步配套依赖，并调整镜像标签。

默认启用 `higress-core` 子 Chart，并与 TokenFlash 一同部署。如果集群中已安装 Higress，请禁用内置 Higress，并将 TokenFlash 指向现有实例：

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  --set higress-core.enabled=false \
  --set-string gateway.ingressClassname="${HIGRESS_INGRESS_CLASS:?}"
```

如需自定义参数，请在安装时使用 `--set key=value` 或 `-f your-values.yaml`。见下文 [Chart 参数](#chart-parameters)。

### 从克隆的仓库安装 { #installing-from-a-cloned-repository }

将 `TOKENFLASH_REPOSITORY` 设为仓库地址，将 `TOKENFLASH_REF` 设为与本版匹配、已核验的标签或分支名。

```bash
git clone --branch "$TOKENFLASH_REF" --single-branch "$TOKENFLASH_REPOSITORY" tokenflash
cd tokenflash/charts
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace
```

### 单独安装 Higress { #installing-higress-separately }

如果设置 `higress-core.enabled=false`，请在部署 TokenFlash 前安装兼容的 Higress 实例：

```bash
# Add the Higress Helm repository
helm repo add higress.io https://higress.io/helm-charts

# Install higress-core (match the version pinned by the TokenFlash chart)
helm install higress higress.io/higress-core \
  --namespace higress-system --create-namespace \
  --version 2.2.8
```

确认 IngressClass 可用，并且名称与 `gateway.ingressClassname` 一致：

```bash
kubectl get ingressclass higress
# NAME      CONTROLLER                      PARAMETERS   AGE
# higress   higress.io/higress-controller   <none>       3m46s
```

Higress 自定义配置见 [Higress 文档](https://higress.cn/en/docs/latest/ops/deploy-by-helm)。

## 访问 TokenFlash { #accessing-tokenflash }

等待 TokenFlash 服务端 Pod 就绪：

```bash
kubectl get pods -n tokenflash-system -w
```

获取初始管理员密码。服务端 Pod 名为 `<release-name>-server-0`——默认 `tokenflash-server` release 对应 `tokenflash-server-server-0`：

```bash
kubectl exec -it -n tokenflash-system tokenflash-server-server-0 -- \
  cat /var/lib/tokenflash/initial_admin_password
```

如果未设置 `server.ingress.hostname`，请从 Ingress 获取 TokenFlash UI 地址。Ingress 名称即 release 名（默认为 `tokenflash-server`）：

```bash
kubectl get ingress -n tokenflash-system tokenflash-server \
  -o jsonpath="{.status.loadBalancer.ingress[0].ip}"
```

在浏览器中打开该地址，使用用户名 `admin` 和上面获取的密码登录。

## 常用配置 { #common-configuration }

### 启用工作节点 DaemonSet { #enabling-worker-daemonsets }

工作节点 DaemonSet 默认禁用（`worker.enabled=false`）。启用后，Chart 会生成一个 CPU 工作节点 DaemonSet（`<release>-worker`），并为 `worker.gpuVendors` 列出的每个 GPU 厂商生成一个 DaemonSet，名称为 `<release>-worker-<vendor>`。

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  --set worker.enabled=true \
  --set 'worker.gpuVendors={nvidia}'
```

支持的 `worker.gpuVendors` 值：`nvidia`、`mthreads`、`amd`、`ascend`、`hygon`、`metax`、`iluvatar`、`cambricon`、`denglin`、`thead`、`intel`。填写其他名称（例如拼写错误）会导致渲染失败，并列出受支持的值。

!!! note

    以 NVIDIA 为例，默认 `nodeSelector` 要求 `feature.node.kubernetes.io/pci-10de.present: "true"`。请核对 NFD 发布的节点标签。没有匹配的节点时，DaemonSet 的期望 Pod 数可能是 0，仅检查 `Pending` 状态会漏掉这种情况。

    `intel` 厂商是个例外：Intel 的 PCI 厂商 ID（`8086`）与网卡和集成显卡共用，因此 Chart 会安装一条 NFD `NodeFeatureRule`，为 Intel 显示类（`03xx`）设备发布 `feature.node.kubernetes.io/pci-03_8086.present` 标签，并结合 `feature.tokenflash.ai/acceleratable=true` 进行调度。这需要集群已安装 NFD `NodeFeatureRule` CRD。如需改用自定义标签（同时跳过内置规则），可设置 `worker.intel.nodeSelector`，例如 `--set-string 'worker.intel.nodeSelector.intel\.feature\.node\.kubernetes\.io/gpu=true'`。仅配备集成显卡的节点会被 Operator 标记为 `acceleratable=false` 并运行 CPU 工作节点；但同时带有 Intel 集成显卡和其他厂商独立显卡（例如 NVIDIA）的工作站节点会因其他厂商显卡被标为 `acceleratable=true`，在启用多厂商模式（如 `worker.gpuVendors={nvidia,intel}`）时仍会同时匹配两个厂商的 DaemonSet 并在主机名反亲和性下发生竞态，此时请设置 `worker.intel.nodeSelector` 将 Intel 工作节点固定到 Intel 独立显卡节点。模型 Pod 通过 `worker.intel.injectionPolicy` 获取 Intel 显卡（默认留空，由运行时按 `Auto` 自动选择：当 Operator 管理 Intel 显卡时使用 KDP，否则回退到 `Env`）；详见 [Intel GPU 要求](requirements.md#intel-gpu)。

只要列出了至少一个 GPU 厂商，即 `worker.gpuVendors` 非空，每个工作节点 Pod 还会获得必需的 `podAntiAffinity`（topologyKey=hostname），防止两个工作节点运行在同一节点上，避免 `hostNetwork: true` 导致端口冲突。

CPU 工作节点 DaemonSet 通过 `nodeSelector` 条件 `feature.tokenflash.ai/acceleratable: "false"`，覆盖未匹配任何 GPU 厂商的节点。设置 `worker.cpuEnabled=false` 可让这些节点不运行工作节点，通常适用于控制平面与 GPU 节点位于同一集群、且不应运行工作节点的场景：

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  --set worker.enabled=true \
  --set worker.cpuEnabled=false \
  --set 'worker.gpuVendors={nvidia}'
```

此时，`worker.gpuVendors` 必须指定至少一个受支持的厂商；否则 Release 不会生成任何工作节点 DaemonSet，安装会被拒绝。无论是否启用 CPU 工作节点，GPU DaemonSet 都保留 `-<vendor>` 后缀，因此关闭 CPU 工作节点不会将任何 GPU DaemonSet 重命名为 `<release>-worker`。

也可以在安装后，通过界面的 **Clusters** 和 **工作节点** 页面添加 GPU 集群和工作节点。

### 使用外部数据库 { #using-an-external-database }

TokenFlash 默认使用内嵌 PostgreSQL 数据库。如需使用外部 PostgreSQL 或 MySQL 数据库，请设置 `server.externalDatabaseURL`：

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  --set-file server.externalDatabaseURL="${TOKENFLASH_DB_URL_FILE:?}"
```

### 使用自定义证书启用 HTTPS { #enabling-https-with-a-custom-certificate }

设置 `server.ingress.hostname`，在 `server.ingress.tls` 下同时提供 PEM 格式的证书和私钥。缺少主机名或其中任意一项时，Helm 会拒绝安装。含私钥的配置文件请放在仓库外并限制读取权限。

```yaml
# values.yaml
server:
  ingress:
    hostname: tokenflash.example.com
    tls:
      cert: |-
        -----BEGIN CERTIFICATE-----
        MIID...
        -----END CERTIFICATE-----
      key: |-
        -----BEGIN PRIVATE KEY-----
        MIIE...
        -----END PRIVATE KEY-----
```

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  -f values.yaml
```

### Higress 网关资源配置 { #sizing-the-higress-gateway }

Higress 网关（Envoy）承载所有客户端推理流量。其内存占用随路由/配置变更频率和并发连接数增长，而 LLM 负载的流式响应会长时间保持连接，因此持续负载下内存会不断攀升。内置 `higress-core` 子 Chart 默认 requests 与 limits 均为 `2` CPU / `2Gi`，不足以支撑长期运行；因此 TokenFlash Chart 将网关的 **limits** 提高到 `4` CPU / `4096Mi`（requests 保持子 Chart 默认的 `2` CPU / `2048Mi`）。

!!! warning

    网关被 OOMKilled 的影响不止是推理中断：所有经网关的在途请求都会断开；如果工作节点通过网关地址访问服务端，所有工作节点连接也会同时断开，触发全集群重连，可能导致模型服务不可用。参见下文 [工作节点直连服务端](#connecting-workers-directly-to-the-server)。

调整规则：

- **在内存触顶前关注它。** 内置 Prometheus 采集的是网关的 Envoy 指标，请对 `envoy_server_memory_allocated` 和 `envoy_server_memory_heap_size` 告警（Higress 部署在其他命名空间时参见 `gateway.namespace`）。`container_memory_working_set_bytes` 是 kubelet/cAdvisor 指标，只有集群级 Prometheus 才有。若正常负载下内存持续逼近 limit，请提高 `higress-core.gateway.resources.limits.memory`，不要等到第一次 OOMKill。
- **网关可用性。** 默认副本数为 `2`（`higress-core.gateway.replicas`）。每个副本都保留完整路由表，增加副本有助于分担并发请求。当 `higress-core.gateway.service.externalTrafficPolicy` 为 `Local` 时，只向有就绪网关端点的节点转发请求。LoadBalancer 类型的服务可通过 `healthCheckNodePort` 检查，NodePort 类型请在外部负载均衡器上单独配置健康检查。
- **内存 limit 才是应对 OOM 的手段。** 子 Chart 自带基于 CPU 利用率的 HPA，可以平滑请求负载，但**不能**防止 OOM——网关内存取决于连接数和请求大小，而非 CPU。即使开启自动扩缩容，也必须为内存 limits 预留足够余量。
- **HPA 会覆盖 `replicas`。** 设置 `higress-core.gateway.autoscaling.enabled=true` 后 Deployment 不再使用 `replicas`，而子 Chart 的 `autoscaling.minReplicas` 默认为 `1`，仅开启 HPA 会让网关缩到 1 个 Pod。只要启用 HPA，就把 `autoscaling.minReplicas` 设为至少 `2`。

```yaml
# values.yaml
higress-core:
  gateway:
    replicas: 2
    resources:
      requests:
        cpu: 2000m
        memory: 4096Mi
      limits:
        cpu: 4000m
        memory: 8192Mi   # raise further if memory keeps climbing
    autoscaling:
      enabled: true
      minReplicas: 2    # the HPA ignores `replicas`; keep this >= 2
      maxReplicas: 5
      targetCPUUtilizationPercentage: 80
```

#### 按图片请求做容量规划 { #sizing-for-image-requests }

路由与连接负载是内存占用的稳定部分，造成尖峰的是请求大小。检查或改写请求的网关插件都会整体缓冲请求体，因此内存随在途请求字节——并发数乘以请求体大小——增长。携带 base64 编码图片的请求是最常见的触发场景：JSON 里每张图片占其文件大小的 1.33 倍。

下表数据来自单个网关 Pod（2 CPU / 4Gi），使用 TokenFlash 默认插件链和 mock 上游，每个用例 60 秒流式负载且均从新启动的 Pod 开始。它们只用于判断量级，不是容量计算公式：

| 图片数 | 请求体 | 并发 | 在途字节 | 高于空载的内存 |
|---|---|---|---|---|
| 1 | 1.3 MB | 64 | 85 MB | 约 0.1 GiB |
| 8 | 10.7 MB | 4 | 43 MB | 约 0.2 GiB |
| 32 | 42.7 MB | 4 | 171 MB | 约 1.8 GiB |
| 32 | 42.7 MB | 16 | 683 MB | **OOMKilled** |

单请求的开销增长快于请求体本身，而且负载结束后内存不会及时回落，所以请按在途字节而不是请求数来做预算。对 4Gi 的 Pod，把在途请求体控制在约 200 MB 以下，或者提高 `higress-core.gateway.resources.limits.memory`（多图流量建议从 8Gi 起步）；增加副本同样有帮助，因为副本会分摊请求。

更多 Higress 自定义配置见 [Higress Helm 文档](https://higress.cn/en/docs/latest/ops/deploy-by-helm)。

### 工作节点直连服务端 { #connecting-workers-directly-to-the-server }

工作节点与服务端之间的注册、心跳、模型/实例 watch（以及 `tunnel` 代理模式下的常驻 WebSocket）属于控制面流量，与客户端推理流量相互独立，**不应经过 Higress 网关**——否则网关重启或被 OOMKilled 时，所有工作节点连接会被同时切断。

Chart 自管的工作节点已正确接线：`worker.enabled=true` 且未设置 `worker.serverURL` 时，工作节点通过集群内 Service（`http://<release>-server.<namespace>.svc:<server.apiPort>`）注册，完全绕过网关。需要自行指定地址时，优先使用 ClusterIP Service（`<release>-server-cluster-ip`）而不是上述 headless Service：headless 名称解析到的是 Pod IP，服务端故障切换后可能失效。

需要重点检查的是通过 **注册集群** 注册的集群（或任何以 `--server-url` 启动的工作节点）。注册 manifest 中的 `worker.serverURL` 由服务端生成，其解析顺序是集群自身的 **服务端 URL**、`server_external_url`、请求 Host——因此除非集群设置了覆盖值，否则就是服务端的*外部* URL。Helm 部署下该 URL 通常就是 ingress 地址，即 Higress 网关。在这种布局下，网关 OOM 的影响范围远超请求中断：

- 所有工作节点同时失去与服务端的连接。`tunnel` 模式下所有经隧道中转的在途推理流被切断，隧道客户端以指数退避（1s 起、上限 60s，带抖动）重连；`direct`/`worker` 模式没有隧道，但模型与实例的 watch 是长连接 HTTP 流，同样会被切断并触发集中重连和重新 list；心跳是周期性调用，只是失败后在下一个周期重试。

- 若中断超过心跳宽限期（`TOKENFLASH_WORKER_HEARTBEAT_GRACE_PERIOD`，默认 150s），工作节点会被判定离线并摘除其模型路由——即使推理进程仍在运行，模型服务也不可用。

要将控制面路径与网关解耦，请让工作节点指向可直达服务端的地址：

- **Register Cluster 注册的集群：** 把集群的 **服务端 URL** 设为直达地址——工作节点与服务端同集群时用集群内 Service，否则用直接指向服务端 Service 的专用 NodePort/LoadBalancer——然后重新获取并应用注册 manifest。应在集群上修改，而不是 `helm upgrade --set worker.serverURL=…`：下次应用 manifest 时 bootstrap Job 会按服务端渲染的 values 重装 worker release，网关 URL 又会回来。也不要在 manifest 管理的 release 旁边再加一个 worker-only release，那会产生重复的 worker DaemonSet（其 Pod 因 `hostNetwork` 端口反亲和而处于 Pending）和第二个 operator。

- **Kubernetes 之外的工作节点：** 启动时用 `--server-url` 指向直达地址。

- **单独安装工作节点。** 手动在同一命名空间安装时，若已有镜像拉取凭据，请设置 `imagePullSecret.create: false`。将 `registrationTokenSecretName` 指向为目标集群准备的 Secret，例如 `registration-token`，其中必须包含 `TOKENFLASH_TOKEN`。仅安装服务端时不会创建此 Secret。工作节点的发行版中须禁用服务端和网关。使用注册清单管理的集群请跳过这一步。

```yaml
# values.yaml for a worker-only release in the server's cluster
server:
  enabled: false
higress-core:
  enabled: false
imagePullSecret:
  create: false
registrationTokenSecretName: registration-token
worker:
  enabled: true
  serverURL: http://tokenflash-server-server-cluster-ip.tokenflash-system.svc:30080
```

这样网关只承载客户端推理流量，网关重启不再影响工作节点的注册、心跳和 watch。代理模式本身参见 [工作节点连接模式](../user-guide/cluster-management.md#worker-connection-modes)。

### 在 Higress 中隔离 Watch 请求 { #isolating-watch-requests-in-higress }

指向服务端 `/v2` API 的 Watch 长连接过去走网关的 `/` 路由，每个请求都会在每个推理 Wasm 过滤器里创建一个 context。context 会钉住创建它的 Wasm VM 代际，因此只要流还开着，Higress 就无法释放旧 VM。服务端现在默认把 `/v2` 前缀下的 `GET` 请求与这些过滤器隔离：它在主 Ingress 旁创建一个 `<release>-api` Ingress（`/v2`，`pathType: Prefix`），以及一个在该路由上禁用推理 Wasm 过滤器的 EnvoyFilter。鉴权和请求头清洗仍然生效；已有的流在重连前继续使用原路由。

由服务端的 `gateway_watch_isolation` 配置项（`--gateway-watch-isolation`、`TOKENFLASH_GATEWAY_WATCH_ISOLATION`）控制：

- `auto`（默认）：网关为 Higress 2.2.8 及以上时启用。版本号读取网关命名空间中 `higress-config` ConfigMap、其次 `higress-gateway` Deployment 上的 `app.kubernetes.io/version` 标签；内置网关使用其打包的版本。无法确定版本时隔离关闭，服务端会在日志中说明原因。
- `on`：无论网关版本都启用。仅用于已知支持按路由 `FilterConfig.disabled` 的网关；旧版 Envoy 会拒绝整个路由配置。
- `off`：不创建资源，并删除之前创建的资源。

对于更早的服务端，服务端 release 上的 `gateway.watchIsolation.enabled=true` 仍是手动开关。它要求 `higress-core.global.enableIstioAPI=true`，并创建一个 `<release>-watch` Ingress，仅匹配对 `/v2/models`、`/v2/model-instances`、`/v2/model-files`、`/v2/inference-backends`、`/v2/benchmarks` 和 `/v2/cache-service-instances` 精确路径、带 `watch=true` 的新 `GET` 请求，以及一个跳过十个推理 Wasm 过滤器的 `<release>-watch-disable-ai-wasm` EnvoyFilter。启用前，如果曾手动创建这些资源，请检查其 Helm 归属。

### 从私有镜像仓库拉取镜像 { #pulling-images-from-a-private-registry }

如需从镜像同步的私有仓库拉取 TokenFlash Server/Worker、higress-plugins 和内置 higress-core gateway/controller/pilot 镜像，请覆盖 `global.hub`：

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace
```

`global.hub` 还会作为 `TOKENFLASH_SYSTEM_DEFAULT_CONTAINER_REGISTRY` 传入 TokenFlash 服务端，确保 vLLM、llama.cpp 等推理引擎镜像从相同仓库拉取。

如果启用了 Promtail 或 Higress 内置的 Plugin 服务端，请[单独配置它们的私有镜像仓库](./air-gapped.md#optional-higress-images-for-helm)。

为 TokenFlash 工作负载提供拉取凭据时，Chart 可以创建名为 `tokenflash-image-pull-secret` 的 `docker-registry` Secret：

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  -f "${TOKENFLASH_PULL_VALUES:?}"
```

如需引用自己预先创建的 Secret，请替换 `global.imagePullSecrets`：

```yaml
global:
  imagePullSecrets:
    - name: my-existing-secret
```

## Chart 参数 { #chart-parameters }

下表列出了最常用的参数。完整权威列表见 Chart 的 `charts/tokenflash-chart/values.yaml` 和 `charts/tokenflash-chart/README.md`。

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `debug` | `false` | 启用调试模式。 |
| `registrationToken` | `null` | 工作节点注册令牌；为 `null` 时生成随机令牌并复用。 |
| `clusterDomain` | `cluster.local` | Kubernetes 集群服务域名后缀。 |
| `global.hub` | `docker.io` | 容器镜像仓库主机；使用私有仓库时覆盖此值。 |
| `global.imagePullSecrets` | `[tokenflash-image-pull-secret]` | 关联到所有 Pod 并传播到子 Chart 的镜像拉取 Secret。 |
| `global.nodeSelector` | `{}` | 所有组件默认使用的 nodeSelector；可由组件级设置替换。 |
| `image.repository` | `tokenflash/tokenflash` | 包含命名空间的镜像仓库；最终引用为 `{global.hub}/{repository}:{tag}`。 |
| `image.tag` | `null` | 镜像标签；默认为 Chart 的 `appVersion`。 |
| `image.pullPolicy` | `IfNotPresent` | 镜像拉取策略。 |
| `imagePullSecret.credentials.registry` | `docker.io` | Chart 创建镜像拉取 Secret 时使用的仓库主机。 |
| `imagePullSecret.credentials.username` | `null` | 仓库用户名；与密码同时设置时创建 Secret。 |
| `imagePullSecret.credentials.password` | `null` | 仓库密码；与用户名同时设置时创建 Secret。 |
| `server.ingress.hostname` | `null` | 服务端的 Ingress 主机名。 |
| `server.ingress.tls.cert` | `null` | Ingress TLS 证书（PEM）；与密钥同时设置时启用 HTTPS。 |
| `server.ingress.tls.key` | `null` | Ingress TLS 私钥（PEM）。 |
| `server.externalDatabaseURL` | `null` | 外部数据库连接字符串（PostgreSQL 或 MySQL）。 |
| `server.dataVolume.hostPath` | `null` | 服务端数据卷的主机路径；使用 hostPath 代替 PVC。 |
| `server.dataVolume.size` | `100Gi` | 服务端数据卷大小（PVC）。 |
| `server.apiPort` | `30080` | API 服务端口。 |
| `server.metricsPort` | `10161` | 服务端指标端口。 |
| `server.environmentConfig` | `{}` | TokenFlash 服务端的额外环境变量。 |
| `server.nodeSelector` | `{}` | 服务端 Pod 的 nodeSelector；非空时替换 `global.nodeSelector`。 |
| `gateway.ingressClassname` | `higress` | Higress IngressClass 名称；找到对应项时启用集群内网关模式。 |
| `gateway.watchIsolation.enabled` | `false` | 为不会自行隔离 `/v2` 路由的旧版服务端提供手动的 Watch 隔离；参见 [在 Higress 中隔离 Watch 请求](#isolating-watch-requests-in-higress)。 |
| `higress-core.enabled` | `true` | 部署内置 Higress 网关；若已安装，则禁用。 |
| `higress-core.gateway.replicas` | `2` | Higress 网关副本数；保持 >= 2 以保证可用性。 |
| `higress-core.gateway.resources` | limits `4` CPU / `4096Mi` | 网关资源；limits 高于子 Chart 默认值。参见 [Higress 网关资源配置](#sizing-the-higress-gateway)。 |
| `higress-core.gateway.autoscaling.enabled` | `false` | 网关的基于 CPU 的 HPA；不能防止 OOM，仍需合理配置内存 limits。 |
| `higress-core.gateway.autoscaling.minReplicas` | `1`                      | 启用 HPA 时的最小副本数；HPA 会覆盖 `replicas`，请设为至少 2。 |
| `worker.serverURL` | `""` | 工作节点注册的服务端地址；为空时使用集群内服务端 Service。避免经由网关路由。 |
| `worker.enabled` | `false` | 生成工作节点 DaemonSet。 |
| `worker.gpuVendors` | `[nvidia]` | GPU 厂商；每个厂商对应一个 DaemonSet，此外还有 CPU DaemonSet。 |
| `worker.cpuEnabled` | `true` | 生成 CPU 工作节点 DaemonSet；设为 `false` 时必须指定 GPU 厂商。 |
| `worker.nodeSelector` | `{}` | 工作节点的基础 nodeSelector；非空时替换 `global.nodeSelector`。 |
| `worker.port` | `10150` | 工作节点服务端口。 |
| `worker.metricsPort` | `10151` | 工作节点指标端口。 |
| `worker.dataDir` | `/var/lib/tokenflash` | 在每个工作节点 Pod 内挂载到 `/var/lib/tokenflash` 的主机路径。 |
| `worker.environmentConfig` | `{}` | TokenFlash 工作节点的额外环境变量。 |

## 卸载 { #uninstallation }

卸载前核对当前上下文、命名空间、发行版名称、资源归属和备份。以下命令只列出资源。未安装的资源类型可以跳过。

```bash
kubectl config current-context
helm list -A
kubectl get pvc -n tokenflash-system
kubectl get instances.worker.tokenflash.ai -A
kubectl get workloads.kueue.x-k8s.io -A
```

1. 控制器仍在运行时，停止接收新任务，逐步停止本次卸载涉及的工作负载。到各租户命名空间检查仍属于本次安装的 `Instance` 和 `Workload`。

2. 如需移除 Operator，清完工作负载后再停用本次安装专用的工作节点和设备控制器，保持 Kueue 运行。仅清理本次安装独占的资源，依次处理 `LocalQueue`、`ClusterQueue`、`AdmissionCheck` 和 `ResourceFlavor`。等待每一步的终结器执行完毕。如果删除卡住，请恢复相应控制器并检查事件。

3. 逐个核对发行版。工作节点 `tokenflash` 和服务端 `tokenflash-server` 可能位于不同命名空间。预演后再对核实过的目标执行 `helm uninstall`，示例中的名称请替换为实际值。

```bash
helm uninstall tokenflash -n tokenflash-system --dry-run
helm uninstall tokenflash-server -n tokenflash-system --dry-run
```

保留共享的 Kueue、NFD 和 Higress 资源，检查是否还有服务使用相关 Webhook 和 APIService。删除 CRD 会删除集群中该类型的所有对象。若计划重新安装，请保留命名空间和服务端 PVC，例如 `tokenflash-data-dir-tokenflash-server-server-0`。回收策略为 `Delete` 时，删除 PVC 还可能删除底层数据。
