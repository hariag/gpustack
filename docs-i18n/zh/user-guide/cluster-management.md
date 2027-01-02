---
translation_status: translated
---

# 集群与工作节点 { #cluster-management }

TokenFlash 支持按集群管理工作节点，并提供多种集群类型。可以通过 `DigitalOcean` 等 **云环境** 创建集群，也可以创建自托管集群并使用 `Docker` 运行命令添加工作节点。此外，还可以将自托管 `Kubernetes` 集群中的全部节点注册为 TokenFlash 工作节点。

## 创建集群 { #create-cluster }

1. 进入 **资源纳管** 下的 **集群** 页面，点击 **添加集群**。
2. 选择自建环境（`Docker` 或 `Kubernetes`）或云环境（`DigitalOcean` 或 `SHUIHUA FUTURE`）。
3. 填写集群名称，同一组织内不能重名。展开 **高级**，核对 **TokenFlash 服务端地址**，按需调整节点配置。
4. 按下方对应环境的说明继续操作。保存集群后，还需在目标环境中完成注册或添加工作节点。

### 创建 Docker 集群 { #create-docker-cluster }

1. 选择 `Docker`，填写 **名称**，点击 **保存**。描述为选填项。
2. 在 **添加节点** 中选择目标主机对应的 GPU 厂商并点击 **下一步**。标有「实验性」的硬件仍处于试验支持阶段。
3. 在目标主机运行 **检查环境** 中的命令，确认检查通过后再继续。
4. 在 **指定参数** 中设置服务端可以访问的 **节点 IP**，也可以使用 **自动检测**。如需复用已有模型文件，请设置 **额外卷挂载**。
5. 复制 **运行指令** 中的脚本，在目标主机执行。自行编写 `docker run` 命令时，可通过 `--token` 或 `TOKENFLASH_TOKEN` 传入注册令牌。请妥善保管令牌。

后续扩容时，在 **集群** 页面找到目标集群，从操作菜单选择 **添加节点**，重复第 2 至第 5 步。

### 注册 Kubernetes 集群 { #register-kubernetes-cluster }

1. 选择 `Kubernetes`。在 **配置** 中填写 **名称**，按用途选择 **模型服务** 或 **GPU 服务**。
2. 展开 **高级**，核对服务端地址、命名空间和 **卷挂载** 的第一项。保留卷名为 `tokenflash-data-dir`，容器内路径和默认主机路径均为 `/var/lib/tokenflash`。编辑已有集群前，请逐台确认实际数据目录。如果原配置缺失保留卷，请按提示补填原主机上的绝对路径。
3. 点击 **保存**，然后选择 **注册集群**。也可以选择 **暂时跳过**，之后在集群列表的操作菜单中注册。
4. 在 **选择硬件类型** 中勾选需要的 GPU 厂商。如需在无 GPU 的节点上部署工作节点，请勾选 **CPU 节点**。纯 CPU 集群还需取消默认选中的 GPU 厂商。至少保留一项。系统会为每个选中的 GPU 厂商生成独立的 DaemonSet，并通过 `nodeSelector` 匹配相应节点。
5. 在目标环境中执行 **检查环境** 提供的命令。检查通过后，进入 **运行指令**。确认 `kubeconfig` 指向目标集群后，通过 `kubectl` 执行生成的命令。最后在控制台确认相应的工作节点已就绪。

#### Kubernetes 集群选项 { #kubernetes-cluster-options }

创建或编辑 `Kubernetes` 集群时，**配置** 步骤除了 **名称** 和 **描述** 外，还提供以下选项：

- **集群类型**（必填）——选择集群用途：
    - **模型服务**——用于 LLM 推理和 API 服务，例如暴露模型 API 和基于 token 的服务。
    - **GPU 服务**——用于按需 GPU 计算，例如交互式开发、训练任务或自定义环境。

**高级** 设置提供以下 Kubernetes 部署选项：

- **命名空间**——生成的集群清单使用的 Kubernetes 命名空间。留空时使用 `tokenflash-system`。
- **卷挂载**——挂载到每个工作节点 Pod 的卷。第一项保留给 TokenFlash 数据目录，由服务端管理；其余各项由你自行配置，为每个挂载指定 **卷名称**、**容器内路径** 和 **只读** 标记，然后选择 **存储来源**：
    - **主机路径**——节点上的路径，并指定 **路径类型**（例如 `Directory`、**目录（不存在则创建）**、`File`、`Socket`、`Character Device`、`Block Device`）。
    - **存储卷声明（PVC）**——已有的 **PVC 名称**，可选只读。
    - `ConfigMap`——**配置名称**，可标记为可选。

    保留项始终位于第一位，名称始终为 `tokenflash-data-dir`，始终以读写方式挂载到 `/var/lib/tokenflash`，并且始终使用 **主机路径** 源——UI 会锁定这些字段，只允许编辑节点上的路径，服务端在每次保存时都会重写它们。它不能被删除、调整顺序或改用其他源类型。通过 API 提交的 `k8s_options` 必须在该位置携带它：不携带的请求会被拒绝而不是被补全，因为 `k8s_options` 会整体替换已保存的选项，而缺少该保留项的请求通常同时丢掉了 **命名空间** 和 **GPU 服务** 设置。在更新中不提交 `k8s_options`，即表示“保持已保存的选项不变”。已保存选项中没有该保留项的集群，按[无法保存 Kubernetes 集群设置](../troubleshooting.md#kubernetes-cluster-settings-cannot-be-saved)中的说明修复。
- **镜像仓库凭证**——从私有镜像仓库拉取 TokenFlash 镜像时使用的镜像拉取 Secret。为每个条目指定 **镜像仓库地址**、**用户名** 和 **密码**。
- **节点选择器**——将此集群的 TokenFlash 工作负载限制到标签匹配的节点。它作为 chart 的 `global.nodeSelector` 传递，各组件会回退使用此值，因此会作用于工作节点 DaemonSet、Operator，以及支持此设置的 Operator 版本所部署的组件（Kueue、Node Feature Discovery 控制平面、CSI 控制器）。两类工作负载有意排除：一类是必须覆盖所服务节点的组件（Node Feature Discovery 标签组件、CSI 节点插件），因为限制它们会导致其他节点没有标签，包括工作节点自身选择所依据的标签；另一类是 chart 安装钩子，它们在 release 存在之前运行，无法等待 release 自身应用的标签。工作节点 DaemonSet 会同时保留 GPU 厂商标签和这些标签，节点必须同时匹配。
- **默认容器镜像仓库**——解析此集群 TokenFlash 镜像所使用的默认镜像仓库。未设置时回退到 TokenFlash 服务端默认值（占位值为 `docker.io`）。
- **Operator 镜像**——TokenFlash Operator 容器镜像覆盖值。留空时使用 TokenFlash 服务端默认值。
- **GPU 服务静态访问地址**——仅当 **集群类型** 为 **GPU 服务** 时显示。Operator 用于访问此集群中 GPU 实例的静态地址（例如 LoadBalancer VIP），可选。
- **节点配置 YAML**——参见下方 [工作节点配置 YAML](#worker-configuration-yaml)。

    **修改主机路径前**，请核对各个工作节点现有的数据目录。新集群的主机路径默认为 `/var/lib/tokenflash`。若已有数据存放在自定义路径，可以继续使用原路径。保存配置不会复制文件。切换路径时，请先迁移数据并核对挂载结果，再恢复工作负载。

#### 命名空间与 Pod Security Admission { #namespaces-and-pod-security-admission }

TokenFlash 会创建自己管理的命名空间：`tokenflash-system`（或 **命名空间** 设置的名称），以及使用此集群的每个组织对应的 `tokenflash-<org>`；并为每个命名空间设置 `privileged` 级别的 [Pod Security Admission](https://kubernetes.io/docs/concepts/security/pod-security-admission/) 标签：

```yaml
pod-security.kubernetes.io/enforce: privileged
pod-security.kubernetes.io/audit: privileged
pod-security.kubernetes.io/warn: privileged
```

**为什么需要它。** Pod Security Admission 是 Kubernetes 内置功能，在 Pod **创建时**执行：不符合相应级别的 Pod 会直接被拒绝，而不是停留在 Pending。模型、缓存服务和基准测试 Pod 确实需要 `baseline` 和 `restricted` 级别禁止的能力：

| 需求 | 需要它的功能 |
| --- | --- |
| 主机网络 | RDMA 将 GID 绑定到网卡地址 |
| hostPort | 分离部署的一对实例向对端提供的侧通道 |
| 主机 IPC | 通过 CUDA-IPC 共享 KV 缓存缓冲区 |
| 设备挂载 | 加速器设备本身 |

预填充/解码部署同时需要这四项，因此缺少标签时，它会最先且最严重地失败。

**为什么设置三个键。** 如果 `warn` 和 `audit` 保持集群默认值，每次创建 Pod 仍会返回警告并写入审计注解。对于本就应获得豁免的命名空间，这些信息会产生噪声，掩盖其他位置真正需要关注的警告。

**影响范围。** `privileged` 表示这些命名空间中的每个 Pod 都免于 Pod Security Admission 限制。因此它们应由 TokenFlash 创建并独占管理，不应与自己的工作负载共享，也不应调度其他工作负载进入其中。这些标签也不会影响 Kyverno、Gatekeeper 或 OPA；它们是独立的准入 webhook，如果其策略禁止主机网络或设备挂载，仍会拒绝这些 Pod。集群运行此类策略时，也请为 TokenFlash 命名空间配置允许规则。

**检查更严格级别会拒绝什么。** 针对自己运行中的工作负载执行以下命令，不会更改任何内容：

```bash
kubectl label --dry-run=server --overwrite ns <namespace> \
  pod-security.kubernetes.io/enforce=baseline
```

API 服务器会根据该级别评估命名空间内现有 Pod，对每个可能被拒绝的 Pod 给出警告，并指出违反的控制项。

#### Helm 配置 { #chart-values }

在 `Kubernetes` 集群表单中展开 **高级**，找到 **Helm 配置（YAML）**。顶层使用 TokenFlash Chart 的键，Operator 的配置写在 `tokenflash-operator` 下。例如，只有集群已提供适用的 S3 CSI 驱动时，才可以使用下方配置跳过安装。

```yaml
tokenflash-operator:
  csi-driver-s3:
    enabled: false
```

接口中的字段为 `k8s_options.helmValues`。发送 `PUT` 时，如果包含 `k8s_options`，就会整体替换该对象。请保留所有原有设置，包括 `volumeMounts` 的第一项。下面的示例先读取现有配置，再提交名称和修改后的对象。先在环境中设置 `TOKENFLASH_SERVER_URL`、`TOKENFLASH_API_KEY` 和 `CLUSTER_ID`，并确保账号有目标集群的写权限。确认目标和变更内容后再保存并重新应用清单。

```bash
set -euo pipefail
url="$TOKENFLASH_SERVER_URL/v2/clusters/$CLUSTER_ID"
auth="Authorization: Bearer $TOKENFLASH_API_KEY"
payload=$(curl -fsS -H "$auth" "$url" | jq -ce '
  select(.k8s_options.volumeMounts[0].name == "tokenflash-data-dir")
  | {name, k8s_options}
  | .k8s_options.helmValues["tokenflash-operator"]["csi-driver-s3"].enabled = false
')
curl -fsS -X PUT -H "$auth" -H "Content-Type: application/json" \
  --data-binary @- "$url" <<< "$payload" | jq '{id, name}'
```

这些 values 会按键逐层、深度优先地合并覆盖从集群推导的配置；列表采用替换而非扩展，与 Helm 本身一致。各键的说明参见 chart 文档：TokenFlash chart 的 `values.yaml`；对于 `tokenflash-operator` 下的配置，参见 TokenFlash Operator chart。

某些路径不会合并，而是会被拒绝：这些路径由 TokenFlash 服务端根据此集群的注册信息推导，用于确保 release 与注册所针对的集群一致，包括工作节点上报位置、运行镜像、镜像仓库及携带令牌的 Secret。API 会指出被拒绝的路径，`helmValues` 字段说明中包含当前列表；本页不重复列举，避免二者不一致。

!!! note

    仅保存集群不会自行更改 Kubernetes 中的内容。请重新执行 **注册集群** 并应用生成的清单；集群内 Job 会比较清单要求的配置与 release 安装时的配置，仅在不同的情况下升级。

!!! note

    如果升级改变了 release 部署的内容，例如为由纯 CPU 节点承载控制平面的集群关闭 CPU 工作节点 DaemonSet（在 `helmValues` 中设置 `worker.cpuEnabled=false`），或取消选择集群不再使用的 GPU 厂商，升级流程会自行移除不再生成的工作节点 DaemonSet。`kubectl apply` 不会删除清单中省略的对象，因此升级 Job 会删除 release 不再生成的每个 `<release>-worker[-<vendor>]` DaemonSet，无论它是否曾归某个 Helm revision 管理。

    在此清理机制出现之前遗留的对象也会采用相同方式移除：应用一次当前清单，Job 就会清理，即使此后配置没有变化。只有完全无法运行 Job 的集群，才需要手动操作：

    ```bash
    kubectl delete daemonset/tokenflash-worker -n tokenflash-system
    kubectl delete daemonset/tokenflash-worker-<vendor> -n tokenflash-system
    ```

    如果只是想升级版本，请保持 **注册集群** 参数（GPU 厂商、选项）与上次应用的清单完全一致。其他任何变动都属于配置更改，而非单纯升级。

!!! warning

    Kueue 和 Node Feature Discovery 不是可选组件。Operator 依赖它们构建调度链，并在启动时等待其 CRD；如果禁用集群尚未自行提供的组件，Operator 将无法启动。关闭当前 release 安装的组件会将其移除；Kueue 的 CRD 来自其 chart，所有 `Workload` 和 `ClusterQueue` 也会随 CRD 一并移除。

#### 卸载 Kubernetes 集群 { #uninstalling-a-kubernetes-cluster }

卸载包括对注册时安装的 release 执行 `helm uninstall`，以及清理从未由 Helm 管理的对象。能否顺利完成取决于一个准备步骤：Operator 组件树（Kueue、Node Feature Discovery、CSI 驱动、设备管理器）部署的控制器，其自定义资源带有 finalizer；卸载会移除控制器，所以必须先删除这些资源，否则其所在命名空间（`tokenflash-system`、`tokenflash-default`）会一直处于 `Terminating`。按以下顺序操作：

1. 先在 TokenFlash 服务端上移除集群运行的内容：删除或迁移部署到该集群的模型，再删除集群记录，确保 TokenFlash 服务端停止向即将消失的工作节点调度。
2. **在控制器仍运行时**删除自定义资源，并等待清理完成。请查询此集群 release 实际管理的资源，不要自行猜测：

    ```bash
    kubectl get crd -o json | jq -r '.items[]
      | select(((.metadata.annotations // {})["meta.helm.sh/release-name"] // "")
        | . == "tokenflash" or . == "tokenflash-kueue"
          or . == "tokenflash-node-feature-discovery"
          or . == "tokenflash-csi-driver-nfs" or . == "tokenflash-csi-driver-s3"
          or . == "tokenflash-operator-device-manager")
      | .metadata.name'
    ```

    对列出的每个 CRD，删除其全部对象，并等待没有对象剩余：

    ```bash
    kubectl delete <crd-name> --all -A          # e.g. clusterqueues.kueue.x-k8s.io
    kubectl get <crd-name> -A                   # empty before you move on
    ```

3. 卸载 release。主 release 为 `tokenflash`；在 chart 接管其对象之前注册的集群中，还存在五个 `tokenflash-*` 应用 release。对不存在的 release 执行 `helm uninstall` 会报错，因此请先检查：

    ```bash
    for release in tokenflash tokenflash-kueue tokenflash-node-feature-discovery \
                   tokenflash-csi-driver-nfs tokenflash-csi-driver-s3 \
                   tokenflash-operator-device-manager; do
      kubectl get secret -n tokenflash-system \
        --selector "owner=helm,name=${release}" >/dev/null 2>&1 || continue
      helm uninstall "${release}" -n tokenflash-system --timeout 10m
    done
    ```

    此处不要传入 `--wait`。使用 `--wait` 时，卸载会运行 Node Feature Discovery 的 **post-delete prune hook**，创建该钩子的 `node-feature-discovery-prune` ServiceAccount 和 ClusterRole，然后阻塞在删除等待中，且等待会超过 `--timeout`（使用 `helm --debug` 已验证：超时后数分钟仍停留在 `waiting for resources to be deleted count=1`，刚创建的 ServiceAccount 也仍存在）。为退出阻塞而终止 Helm，会导致 prune RBAC 无归属地遗留，因此步骤 4 会手动移除这些对象。没有 `--wait` 时，卸载会及时返回，钩子资源与其他资源一起清理，对象同样会被移除；步骤 4 会清理从未由 Helm 管理的残留对象。

4. 移除 `helm uninstall` 未处理的内容。Helm 从不删除 CRD，Operator 还会注册三类没有任何 release 管理的集群级对象：

    - **Operator 自身的 CRD**——`worker.tokenflash.ai` 下的 `devices`、`instances` 和 `instancetypes`。它们由 Operator 在启动时创建，而非由 chart 创建，因此没有 `meta.helm.sh/release-name` 注解，也不会出现在步骤 2 的发现查询中。`instancetype` 对象保留 `tokenflash.ai/controlled` finalizer；请在删除 CRD 前或删除过程中移除它（见下文），否则 CRD 会一直处于删除状态，该组 API 也不会消失。
    - **Operator 的准入 webhook**——`tokenflash-worker-mutation`（Mutating）和 `tokenflash-worker-validation`（Validating）。它们将请求转发到 Operator 的 Service，失败时拒绝请求，因此在删除之前，对 `worker.tokenflash.ai` 对象的每次写入（包括下方移除 finalizer 的操作）都会被拒绝，并报告 `service "tokenflash-operator-worker" not found`。
    - **Operator 的 APIService**——`v1.tokenflash.ai` 和 `v1.worker.tokenflash.ai`，同样由 Operator 的 Service 支撑。它们移除前，卡在删除中的命名空间会针对这些组报告 `stale GroupVersion discovery`，且无法完成删除。

    ```bash
    kubectl delete mutatingwebhookconfiguration tokenflash-worker-mutation --ignore-not-found
    kubectl delete validatingwebhookconfiguration tokenflash-worker-validation --ignore-not-found
    kubectl delete apiservice v1.tokenflash.ai v1.worker.tokenflash.ai --ignore-not-found
    kubectl delete crd devices.worker.tokenflash.ai instances.worker.tokenflash.ai \
      instancetypes.worker.tokenflash.ai --ignore-not-found
    ```

    Node Feature Discovery 的 prune RBAC 也可能在 `helm uninstall` 后残留。`ClusterRole/node-feature-discovery-prune` 及其绑定属于 post-delete prune hook 资源（参见上文 `--wait` 说明），在钩子执行中途终止 Helm 时会无归属地遗留。后续注册会拒绝安装，而不会接管它们，因此请一并移除：

    ```bash
    kubectl delete clusterrole node-feature-discovery-prune --ignore-not-found
    kubectl delete clusterrolebinding node-feature-discovery-prune --ignore-not-found
    ```

    然后移除集群级 bootstrap RBAC，最后移除命名空间。`tokenflash-system` 还存放 bootstrap ConfigMap、ServiceAccount 和注册令牌 Secret，删除命名空间也会将它们删除：

    ```bash
    kubectl delete clusterrolebinding tokenflash-bootstrap --ignore-not-found
    kubectl delete namespace tokenflash-default tokenflash-system
    ```

5. *（可选）* 清理各节点仍保留的数据。工作节点 Pod 从主机挂载 `/var/lib/tokenflash`，上述步骤都不会触及它；其中保存下载的模型权重和缓存。保留它不影响重新安装：在相同节点上再次注册集群时，会重新使用此目录，跳过已有内容的下载，因此仅在存储空间需要用于其他用途时才删除：

    ```bash
    rm -rf /var/lib/tokenflash
    ```

使用 `kubectl get all -n tokenflash-system`（应返回 `NotFound`）、`kubectl get clusterrolebinding | grep tokenflash`、`kubectl get ds -A | grep -E 'tokenflash|csi'` 验证；对于只有步骤 4 才会移除的对象，使用 `kubectl get apiservice,mutatingwebhookconfiguration,validatingwebhookconfiguration 2>/dev/null | grep tokenflash` 和 `kubectl get crd | grep -E 'tokenflash|worker\.tokenflash'`（二者都应无输出）。

如果命名空间已卡在 `Terminating`，说明其中的对象仍带有 finalizer，但对应控制器已不存在。找到这些对象，再手动移除 finalizer；仅在你正在移除的集群中这样做才安全。请先删除准入 webhook（步骤 4），否则补丁操作本身也会被 Service 已不存在的 webhook 拦截：

```bash
kubectl api-resources --verbs=list --namespaced -o name |
  xargs -n1 -I{} sh -c 'kubectl get {} -n tokenflash-default -o name 2>/dev/null'
kubectl patch <kind>/<name> -n tokenflash-default \
  -p '{"metadata":{"finalizers":null}}' --type=merge
```

相同的移除方式也适用于集群级残留对象。保留 `tokenflash.ai/controlled` finalizer 的 `instancetype.worker.tokenflash.ai` 对象，会使其 CRD（以及整个 `worker.tokenflash.ai` 组）一直处于删除状态：`kubectl patch instancetypes.worker.tokenflash.ai <name> -p '{"metadata":{"finalizers":null}}' --type=merge`。

### 创建 DigitalOcean 集群 { #creating-digitalocean-cluster }

1. 在 **配置** 步骤中，**名称** 为必填字段，**描述** 为可选字段。创建或选择用于访问 DigitalOcean API 的云凭据。选择支持 GPU Droplet 的区域。还必须配置新建 DigitalOcean Droplet 可以访问的 **TokenFlash 服务端地址**。
2. 单击 **下一步**。
3. 添加一个或多个 **节点池**。每个节点池 可指定 **名称**、**实例类型**、**操作系统镜像**、**副本数**、**批大小**、**标签** 和 **存储卷**。
4. 配置完节点池 后，单击 **保存**。

集群创建后也可以添加更多节点池。

1. 进入 **集群** 页面。
2. 找到要添加节点池 的 `DigitalOcean` 集群。
3. 单击操作列中的省略号按钮，然后选择 **添加节点池**。
4. 使用上方步骤 3 中的选项添加新节点池。

### 创建 SHUIHUA FUTURE 集群 { #creating-shuihua-future-cluster }

1. 在 **配置** 步骤中，**名称** 为必填字段，**描述** 为可选字段。创建或选择用于访问 Shuihua API 的云凭据。Shuihua 不区分区域，因此无需选择区域。还必须配置新建实例可以访问的 **TokenFlash 服务端地址**。
2. 此提供商必须设置 **默认容器镜像仓库**：Shuihua 实例无法访问 Docker Hub，因此解析到 Docker Hub 的镜像仓库会被拒绝。字段建议 `quay.io` 和 `swr.cn-south-1.myhuaweicloud.com`，也接受其他可访问的仓库，例如自建 Harbor 或镜像站。
3. 单击 **下一步**。
4. 添加一个或多个 **节点池**。每个节点池 可指定 **名称**、**实例类型**、**操作系统镜像**、**副本数**、**批大小** 和 **标签**。**实例类型** 是 Shuihua 规格模板，列表显示 GPU 型号、每小时价格和剩余库存；售罄模板不可选择。不提供卷选项，因为 Shuihua 没有块存储 API。
5. 配置完节点池 后，单击 **保存**。

集群创建后也可以添加更多节点池，方式与 DigitalOcean 集群相同。

Shuihua 实例位于 NAT 后，仅映射端口 22 和 80，因此集群默认使用 `tunnel` 代理模式，工作节点通过 TokenFlash 服务端的 WebSocket 隧道提供推理服务。列表中的 IP 是实例私有地址；请在工作节点上使用 **查看 SSH 访问信息** 获取实际可访问的端点。完整步骤参见[使用 Shuihua 添加 GPU 集群](../tutorials/adding-gpucluster-using-shuihua.md)。

### 管理节点池 { #operating-worker-pools }

可以在 **集群** 页面管理云提供商集群的节点池：

1. 进入 **集群** 页面。
2. 找到要管理的云提供商集群，展开查看其节点池。
3. 要编辑工作节点的副本数，请直接在工作节点列修改。
4. 要编辑节点池，单击 **编辑** 按钮，并按需更新 **名称**、`Replica`、**批大小** 和 **标签**。
5. 要删除节点池，单击其操作列中的省略号按钮，然后选择 **删除**。

## 更新集群 { #update-cluster }

1. 进入 **集群** 页面。
2. 找到要编辑的集群。
3. 单击 **编辑** 按钮。
4. 根据需要更新 **名称**、**描述** 和 **节点配置 YAML**。
5. 单击 **保存** 按钮。

## 删除集群 { #delete-cluster }

1. 进入 **集群** 页面。
2. 找到要删除的集群。
3. 单击操作列中的省略号按钮，然后选择 **删除**。
4. 确认删除。
5. 集群中仍有模型或工作节点时，无法删除集群。

## 工作节点配置 YAML { #worker-configuration-yaml }

创建或更新集群时，可以使用以下 YAML 示例预定义工作节点配置：

```yaml
debug: false
cache_dir: "/var/lib/tokenflash/cache"
log_dir: "/var/lib/tokenflash/log"
worker_port: 10150
worker_metrics_port: 10151
disable_worker_metrics: false
service_port_range: "40000-40063"
ray_port_range: "41000-41999"
system_reserved:
  ram: 0
  vram: 0
insecure_tls: false
```

节点服务使用 `worker_port`（默认 10150），监控使用 `worker_metrics_port`（默认 10151）。两个端口应取 1 至 65535 之间的不同整数。在 Kubernetes 中，还要检查 Helm 配置中的 `worker.port` 和 `worker.metricsPort`。即使关闭了指标采集，Service 仍会声明这两个端口。

`kv_transfer_ifname` 用于设置内置 vLLM NIXL 和 SGLang NIXL 部署在集群内传输 KV 缓存时的默认设备。如果节点的接口名称不同，请通过 **编辑节点**为各节点选择本机设备。参见 [KV 传输接口](pd-disaggregation.md#the-kv-transfer-interface)。

上方 YAML 列出了 **节点配置 YAML** 中的常用设置。各选项的含义参见完整的 TokenFlash [配置文件文档](../cli-reference/start.md#config-file)。`proxy_mode` 选项控制 TokenFlash 服务端访问工作节点的方式，参见 [工作节点连接模式](#worker-connection-modes)。

`container_namespace` 用于替换 TokenFlash 默认工作节点、Runner 和 Runtime 镜像的 `tokenflash` 命名空间。例如，将集群的 **默认容器镜像仓库** 设置为 `registry.example.com`，并设置 `container_namespace: tokenflash-ai` 后，默认工作节点镜像解析为 `registry.example.com/tokenflash-ai/tokenflash:<version>`，Runner 和 Runtime 镜像分别解析到 `registry.example.com/tokenflash-ai/runner` 和 `registry.example.com/tokenflash-ai/runtime` 下。显式设置的 `image_name_override` 优先于此配置；显式设置的集群 `image_repo` 仅覆盖工作节点镜像，Runner 和 Runtime 镜像仍使用 `container_namespace`。

`Docker` 和 `Kubernetes` 集群的默认容器镜像仓库不在此 YAML 中设置；请通过 **高级** 设置中的集群级 **默认容器镜像仓库** 选项配置。对于 `Kubernetes` 集群，**命名空间** 选项控制的是 Kubernetes 资源命名空间，而不是容器镜像命名空间（参见 [Kubernetes 集群选项](#kubernetes-cluster-options)）。

## 工作节点连接模式 { #worker-connection-modes }

要将推理请求转发给工作节点上的模型实例，TokenFlash 服务端和 API 网关需要能够通过网络访问该工作节点。工作节点的 `proxy_mode` 选项通过 [工作节点配置 YAML](#worker-configuration-yaml) 或 `--proxy-mode` 参数设置，用于选择此路径：

- `direct`——TokenFlash 服务端和网关直接连接工作节点公布的地址和端口。开销最低，但 TokenFlash 服务端必须能够直接访问工作节点。
- `worker`——请求通过工作节点内置的 HTTP 反向代理，再由其转发给本地推理进程。TokenFlash 服务端仍须能访问工作节点，但只需暴露工作节点端口。
- `tunnel`——工作节点保持一条到 TokenFlash 服务端的**出站** WebSocket 连接，TokenFlash 服务端仅通过该隧道访问工作节点。工作节点无法接受来自 TokenFlash 服务端的入站连接时，请使用此模式。

TokenFlash 服务端内嵌工作节点默认为 `direct`，独立工作节点默认为 `worker`。

!!! note

    无论使用哪种代理模式，在 Kubernetes 部署中工作节点的 `--server-url`（注册、心跳、watch 以及 tunnel WebSocket）都应**不经过 Higress 网关**直达服务端：若指向网关的 ingress 地址，网关重启或被 OOMKill 会让所有工作节点同时断连，后果见 [工作节点直连服务端](../installation/helm.md#connecting-workers-directly-to-the-server)。优先使用服务端的集群内 Service 地址。Docker 与嵌入式部署有所不同：那里服务端的 `port`（默认 80）本身就是嵌入式 Higress 监听端口，API 监听在 `api_port`（默认 30080），因此默认的 Add 工作节点命令（使用请求 Host）会让工作节点经由网关连接；只有在工作节点能访问 API 端口时才把它用于 `--server-url`。

### 隧道模式（工作节点位于防火墙或 NAT 后） { #tunnel-mode-worker-behind-a-firewall-or-nat }

在 `direct` 和 `worker` 模式下，连接由 TokenFlash 服务端发起，因此 TokenFlash 服务端必须能够访问工作节点。但这并非总能实现，例如工作节点位于防火墙或 NAT 后、处于不同网络，或位于仅允许出站流量的私有子网中。

`tunnel` 模式反转了连接方向：连接**单向**从工作节点建立到 TokenFlash 服务端。

1. 工作节点向 TokenFlash 服务端建立持久出站 WebSocket 连接，使用与注册相同的 `--server-url` 端点，通过自身令牌认证，并在连接中断时自动重连。
2. TokenFlash 服务端在代理端口运行 HTTP/HTTPS 代理（默认 `30079`，通过 `--proxy-port` 设置）。
3. 网关需要访问隧道模式工作节点上的模型实例时，会将请求路由到 TokenFlash 服务端的代理端口，再通过已有隧道转发到工作节点。

由于工作节点只主动向外连接，工作节点侧无需开放任何入站端口。它只需能够访问 TokenFlash 服务端的 API 端口，同时网关必须能够访问 TokenFlash 服务端的代理端口。

要启用此模式，请将工作节点的 `proxy_mode` 设置为 `tunnel`：

```yaml
proxy_mode: tunnel
```

如果工作节点必须通过 HTTP 正向代理访问 TokenFlash 服务端，请将 `--server-url` 保持为 TokenFlash 服务端的地址（例如 `https://tokenflash.example.com`），并在工作节点的环境变量中设置 `HTTPS_PROXY=http://proxy.example.com:3128`。代理需允许通过 `CONNECT` 访问服务端的 HTTPS 端口。

`wss://` 和 `ws://` 隧道均支持通过工作节点环境变量配置 HTTP 或 HTTPS 代理。`wss://` 依次检查 `WSS_PROXY`、`HTTPS_PROXY`，`ws://` 依次检查 `WS_PROXY`、`HTTPS_PROXY`、`HTTP_PROXY`。隧道会忽略系统代理设置、`SOCKS_PROXY` 和 SOCKS 地址。

如果仅下载时需要代理，请在**升级前**将服务端的主机名或 IP 地址加入 `NO_PROXY`，以保持隧道直连。IPv4 CIDR 网段（例如 `10.0.0.0/8`）仅在 `--server-url` 中直接填写 IP 地址时生效。
