# 通过 Helm 升级 { #upgrade-via-helm }

对于基于 Kubernetes 安装的 TokenFlash，可以使用 `helm upgrade` 升级。

以下升级说明仅适用于 TokenFlash v2.2.0 及更高版本，这是首个支持通过 Helm 部署的版本。

!!! note

    使用 Higress 在 Kubernetes 上部署和升级 TokenFlash 目前属于**实验性**功能。

!!! warning

    **先备份：** 升级之前，强烈建议备份数据库。

    如果使用内置的内嵌 PostgreSQL 数据库，其数据位于 TokenFlash 服务端的 PVC 中。PVC 名称为 `tokenflash-data-dir-<release-name>-server-0`，例如默认 `tokenflash-server` Release 对应 `tokenflash-data-dir-tokenflash-server-server-0`。该 PVC 在 TokenFlash 服务端 Pod 内挂载到 `/var/lib/tokenflash`，内嵌 PostgreSQL 数据目录位于挂载路径下的 `postgresql/data`。升级前请备份。

    如果使用外部数据库（`server.externalDatabaseURL`），请改用数据库提供方的备份流程。

!!! note

    请将 Helm values 和包含 `TOKENFLASH_SYSTEM_SETTINGS_KEY` 的 Secret 与数据库分开备份。

    如果当前版本已支持设置页，请先使用当前 Chart 版本和原有配置执行一次 `helm upgrade`，加上 [`--set-string server.environmentConfig.TOKENFLASH_SYSTEM_SETTINGS_READ_ONLY=true`](../environment-variables.md#authentication-security)。等待所有服务端 Pod 重启并进入只读模式后，再升级版本。

    保持各副本使用相同的密钥和部署参数。如果部署参数将覆盖尚未挂起的在线配置组，新副本会在就绪前停止启动。撤销冲突参数后重试。升级期间保持只读。所有服务端都升级完成后，更新 UI，再将该参数设为 `false`，等待所有服务端 Pod 滚动更新完成。

    若要回退到仅支持 Loki 查询 URL 的版本，请先在当前版本允许写入时，通过设置页清除查询凭据。若目标版本不支持设置页，请在回退前通过部署参数恢复必要的集成。

## Helm 升级中的追踪存储 { #trace-storage-on-helm-upgrades }

使用内置 Tempo 时，请在每个服务端 Pod 内为工作节点的追踪上报预留 TCP 端口 `30082`。端口冲突会导致服务端启动失败。如需更换内部端口，请在升级前修改 values 文件中的 `server.environmentConfig.TOKENFLASH_TRACE_INGEST_PORT`。如需关闭追踪，请设置 `tracing.enabled=false`。

内置 Tempo 作为独立工作负载运行。升级原先在服务端 Pod 内运行 Tempo 的 release 时，新 Tempo 工作负载会使用自己的存储卷。Helm 将旧的 `<data_dir>/tempo` 文件留在服务端数据卷上。若需保留历史 Trace，请单独备份这些文件。

新 Tempo Pod 默认使用 `emptyDir`，每次替换 Pod 时都会从空的追踪存储开始。若要在后续替换 Pod 时保留 Trace，请在升级前将 `tracing.tempo.existingClaim` 设为已有的 PVC。参见[配置 Helm](../user-guide/observability.md#configure-helm)。

## 升级 Release { #upgrade-the-release }

如果为内置 Tempo 配置了 `tracing.tempo.queryTLSSecretName`，请先更新该 Secret，再升级。将 `tls.crt` 和 `tls.key` 的值分别设为与 `client.crt` 和 `client.key` 相同。内置 Higress 使用这两个字段向 Tempo 进行身份认证。

使用已验证源码版本中的 `charts/tokenflash-chart`。Chart 版本和应用版本单独管理。`TOKENFLASH_REGISTRY` 填镜像仓库主机，`TOKENFLASH_IMAGE_TAG` 填固定标签，`TOKENFLASH_VALUES` 填复核过的配置文件路径。在仓库根目录执行以下示例。命令要求命名空间中只有一个名为 `tokenflash` 或 `tokenflash-server` 的服务端发行版。

```bash
RELEASE_NAME=$(kubectl get statefulset -n tokenflash-system \
  -o jsonpath='{range .items[*]}{.metadata.annotations.meta\.helm\.sh/release-name}{"\n"}{end}' \
  | grep -E '^tokenflash(-server)?$' | sort -u)
[ "$(printf '%s\n' "$RELEASE_NAME" | grep -c .)" -eq 1 ] \
  || { echo "expected one TokenFlash server release in tokenflash-system, got: '$RELEASE_NAME'" >&2; false; } \
  && helm upgrade "$RELEASE_NAME" ./charts/tokenflash-chart \
    --namespace tokenflash-system \
    --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
    --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
    -f "${TOKENFLASH_VALUES:?}"
```

!!! warning

    若匹配到多个发行版，请先核实命名空间和 Helm 注解再继续。确认 PVC 和数据路径已指向迁移后的数据。Helm 升级不会自动复制卷或转换已有注册凭据。

## TokenFlash 服务端和工作节点的升级顺序 { #server-and-worker-ordering }

TokenFlash 服务端部署为 `StatefulSet`，Chart 管理的工作节点部署为 `DaemonSet`，因此 Release 升级时，两者都会滚动更新到新镜像。由于 TokenFlash 服务端和工作节点属于**同一个 Release**，单次 `helm upgrade` 无法保证“先 TokenFlash 服务端，后工作节点”的顺序。如果环境要求严格顺序，请先等待 TokenFlash 服务端 Pod 就绪，再允许工作节点 Pod 滚动更新：

```bash
kubectl rollout status "statefulset/${RELEASE_NAME:?}-server" -n tokenflash-system
```

通过 TokenFlash 集群在 Chart 之外注册的工作节点，例如通过界面添加的 Docker 或 Kubernetes 集群，不受此 Helm Release 管理，必须按照[升级集群部署](cluster.md)中的步骤升级。
