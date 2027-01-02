# Installation via Helm

Since v2.2.0, TokenFlash can be deployed on Kubernetes with an in-cluster [Higress](https://higress.io/) API gateway using the official Helm chart.

!!! note

    Deploying TokenFlash on Kubernetes with Higress is currently considered **experimental**. Review the [limitations](#limitations) before proceeding.

## Prerequisites

| Component  | Version    |
| ---------- | ---------- |
| Helm       | >= v3.18.4 |
| Kubernetes | >= v1.30.0 |
| TokenFlash   | >= v2.2.0  |

In addition:

- A default `StorageClass` must be configured in the cluster for the server's data volume (in k3s the default is `local-path`). Alternatively, set `server.dataVolume.hostPath` to use a host path volume instead of a PVC.
- For GPU workers, ensure the appropriate GPU drivers and container toolkits are installed on the nodes (see [Installation Requirements](./requirements.md)), and that [Node Feature Discovery (NFD)](https://kubernetes-sigs.github.io/node-feature-discovery/) is installed so GPU nodes are labeled.

## Limitations

- The server runs in a `StatefulSet` with one replica by default. For `server.replicas` greater than one, configure `server.externalDatabaseURL` first. Each replica needs the same external database. The default anti-affinity policy places each replica on a different node.
- For the server, the default `tokenflash-data-dir` volume is backed by a PVC. Worker pods use the host path `/var/lib/tokenflash` by default and always mount the data volume at `/var/lib/tokenflash`. For upgrades, verify that the target storage contains the original data before switching workloads. A newly created empty directory does not transfer existing files.
- By default, the bundled embedded `PostgreSQL` database is used. It is recommended to specify an external database via `server.externalDatabaseURL` for production.
- Higress plugins are served by a dedicated Deployment installed alongside TokenFlash, running on the tokenflash server image by default so its plugin modules stay version-locked to the server. The Higress gateway downloads plugins from this service on restart; if the service is unavailable, gateway startup is blocked until the plugins become accessible. Every gateway replica downloads each plugin module from this service at start, all at once, so the service's resources (`higressPlugins.resources`) must carry that burst: a download the service cannot finish within the gateway agent's timeout leaves that gateway pod unready until it is restarted.
- The bundled `higress-core` sub-chart deploys Higress as the cluster's ingress controller. If another ingress controller is already running, set `higress-core.enabled=false` and point `gateway.ingressClassname` at an existing Higress instance.

## Install k3s (optional)

The following steps use k3s as an example Kubernetes distribution. Other CNCF-conformant distributions (RKE2, kubeadm-based clusters, or managed cloud Kubernetes) work as well, as long as they meet the version requirements above.

Install k3s with Traefik disabled, since Higress is used as the ingress controller. For high-availability k3s clusters, refer to the [k3s documentation](https://docs.k3s.io/datastore/ha).

```bash
curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION=v1.30.11+k3s1 INSTALL_K3S_EXEC="--disable=traefik" sh -
```

Verify the setup:

```bash
kubectl version
```

## Install TokenFlash with Helm

Use the chart bundled with this release. From the repository root, change to `charts/`. Set `TOKENFLASH_REGISTRY` to the registry host and `TOKENFLASH_IMAGE_TAG` to the verified image tag. The examples use the `tokenflash` namespace on that registry.

For an existing Higress installation, set `HIGRESS_INGRESS_CLASS` to its actual IngressClass name. Use one installation example at a time. For an existing release, review the effective values before upgrading. Set `TOKENFLASH_DB_URL_FILE` to a protected single-line file without a trailing newline, or `TOKENFLASH_PULL_VALUES` to a protected file containing the registry credentials as needed.

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace
```

!!! note

    The release is deliberately named `tokenflash-server` instead of `tokenflash`: registering the server's own cluster as a worker (via **Register Cluster**) installs a worker-only Helm release whose name is fixed to `tokenflash` in the same `tokenflash-system` namespace. A distinct name for the server release avoids this conflict, so registering the same-namespace cluster and upgrading its workers later carry no release-name risk. An existing installation released as `tokenflash` keeps working; only run `helm upgrade tokenflash-server …` if you install with the name shown above.

    This holds for the default `worker.enabled=false`. If you enable chart-managed workers on the server release (`worker.enabled=true`), the server release also renders objects with fixed names — the `worker-config` ConfigMap, the `worker` Service and the `registration-token` Secret — and registering the same namespace is then refused by the bootstrap pre-flight check (after the registration manifest has already replaced the `registration-token` Secret the server pod reads). With workers enabled on the server release, register the cluster into a different namespace instead.

To install a different version, check out the matching code, mirror its dependencies and use the matching image tag.

By default, the `higress-core` sub-chart is enabled and deployed alongside TokenFlash. If you already have Higress installed in your cluster, disable the bundled Higress and point TokenFlash at your existing instance:

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  --set higress-core.enabled=false \
  --set-string gateway.ingressClassname="${HIGRESS_INGRESS_CLASS:?}"
```

To customize parameters, use `--set key=value` or `-f your-values.yaml` during installation. See [Chart Parameters](#chart-parameters) below.

### Installing from a Cloned Repository

Set `TOKENFLASH_REPOSITORY` to your repository URL and `TOKENFLASH_REF` to a verified release tag or branch for this version.

```bash
git clone --branch "$TOKENFLASH_REF" --single-branch "$TOKENFLASH_REPOSITORY" tokenflash
cd tokenflash/charts
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace
```

### Installing Higress Separately

If you set `higress-core.enabled=false`, install a compatible Higress instance before deploying TokenFlash:

```bash
# Add the Higress Helm repository
helm repo add higress.io https://higress.io/helm-charts

# Install higress-core (match the version pinned by the TokenFlash chart)
helm install higress higress.io/higress-core \
  --namespace higress-system --create-namespace \
  --version 2.2.8
```

Verify the IngressClass is available, and that its name matches `gateway.ingressClassname`:

```bash
kubectl get ingressclass higress
# NAME      CONTROLLER                      PARAMETERS   AGE
# higress   higress.io/higress-controller   <none>       3m46s
```

For Higress customization, refer to the [Higress documentation](https://higress.cn/en/docs/latest/ops/deploy-by-helm).

## Accessing TokenFlash

Wait for the server pod to become ready:

```bash
kubectl get pods -n tokenflash-system -w
```

Retrieve the initial admin password. The server pod is named `<release-name>-server-0` — `tokenflash-server-server-0` for the default `tokenflash-server` release:

```bash
kubectl exec -it -n tokenflash-system tokenflash-server-server-0 -- \
  cat /var/lib/tokenflash/initial_admin_password
```

If you did not set `server.ingress.hostname`, obtain the TokenFlash UI address from the ingress, which carries the release name (`tokenflash-server` for the default release):

```bash
kubectl get ingress -n tokenflash-system tokenflash-server \
  -o jsonpath="{.status.loadBalancer.ingress[0].ip}"
```

Open the address in a browser and log in with username `admin` and the password retrieved above.

## Common Configuration

### Enabling Worker DaemonSets

Worker DaemonSets are disabled by default (`worker.enabled=false`). When enabled, the chart renders a CPU worker DaemonSet (`<release>-worker`), and one DaemonSet per GPU vendor listed in `worker.gpuVendors` (named `<release>-worker-<vendor>`).

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  --set worker.enabled=true \
  --set 'worker.gpuVendors={nvidia}'
```

Supported `worker.gpuVendors` values: `nvidia`, `mthreads`, `amd`, `ascend`, `hygon`, `metax`, `iluvatar`, `cambricon`, `denglin`, `thead`, `intel`. Any other name (for example a typo) makes the render fail and lists the supported values.

!!! note

    For NVIDIA, for example, the `nodeSelector` requires `feature.node.kubernetes.io/pci-10de.present: "true"` by default. Check the labels published by NFD. If no node matches, the DaemonSet can have zero desired pods. Looking only for `Pending` pods can miss this condition.

    The `intel` vendor is the exception: Intel's PCI vendor ID (`8086`) is shared with NICs and integrated GPUs, so the chart installs an NFD `NodeFeatureRule` that publishes `feature.node.kubernetes.io/pci-03_8086.present` for Intel display-class (`03xx`) devices, and selects on it together with `feature.tokenflash.ai/acceleratable=true`. This requires the NFD `NodeFeatureRule` CRD. To use your own labels instead (this also skips the bundled rule), set `worker.intel.nodeSelector`, e.g. `--set-string 'worker.intel.nodeSelector.intel\.feature\.node\.kubernetes\.io/gpu=true'`. Nodes that only carry an integrated GPU are marked `acceleratable=false` by the operator and run the CPU worker instead; however, a workstation node with an Intel integrated GPU alongside another vendor's discrete GPU (for example NVIDIA) is `acceleratable=true` via the other vendor, so it matches both vendor DaemonSets when multiple vendors are enabled (e.g. `worker.gpuVendors={nvidia,intel}`) and races under the hostname anti-affinity — set `worker.intel.nodeSelector` to pin Intel workers to discrete Intel GPU nodes. Model Pods get their Intel cards through `worker.intel.injectionPolicy` (empty by default, letting the runtime use `Auto`: KDP when the operator manages Intel cards, falling back to `Env` otherwise); see the [Intel GPU requirements](requirements.md#intel-gpu).

Whenever at least one GPU vendor is listed (i.e. `worker.gpuVendors` is non-empty), every worker pod additionally gets a required `podAntiAffinity` (topologyKey=hostname) so two workers cannot share a node — this protects the `hostNetwork: true` ports from collision.

The CPU worker DaemonSet covers the nodes no GPU vendor claims, through the `nodeSelector` `feature.tokenflash.ai/acceleratable: "false"`. Set `worker.cpuEnabled=false` to leave those nodes alone — typically when the control plane shares the cluster with the GPU nodes and must not gain workers:

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  --set worker.enabled=true \
  --set worker.cpuEnabled=false \
  --set 'worker.gpuVendors={nvidia}'
```

`worker.gpuVendors` must then name at least one supported vendor; otherwise the release would render no worker DaemonSet at all and the install is refused. The GPU DaemonSets keep their `-<vendor>` suffix either way, so turning the CPU one off never renames one of them to `<release>-worker`.

Alternatively, add GPU clusters and worker nodes through the UI on the **Clusters** and **Workers** pages after installation.

### Using an External Database

By default TokenFlash uses the embedded PostgreSQL database. To use an external PostgreSQL or MySQL database, set `server.externalDatabaseURL`:

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  --set-file server.externalDatabaseURL="${TOKENFLASH_DB_URL_FILE:?}"
```

### Enabling HTTPS with a Custom Certificate

Set `server.ingress.hostname` and supply both PEM files under `server.ingress.tls`. Helm rejects an incomplete pair or a missing hostname. Keep the private key in a protected values file outside the repository.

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

### Sizing the Higress Gateway

The Higress gateway (Envoy) carries all client inference traffic. Its memory footprint grows with route/configuration churn and the number of concurrent connections, and LLM workloads hold connections open for long streaming responses — so memory keeps climbing under sustained load. The bundled `higress-core` sub-chart defaults to `2` CPU / `2Gi` for both requests and limits, which is not enough for sustained operation; the TokenFlash chart therefore raises the gateway **limits** to `4` CPU / `4096Mi` (requests keep the sub-chart defaults of `2` CPU / `2048Mi`).

!!! warning

    An OOMKilled gateway is not just an inference interruption. Every in-flight request through the gateway is dropped, and — if workers reach the server through the gateway address — every worker connection drops with it, triggering a cluster-wide reconnect that can take model services offline. See [Connecting Workers Directly to the Server](#connecting-workers-directly-to-the-server) below.

Tuning rules:

- **Watch memory before it hits the limit.** The bundled Prometheus scrapes the gateway's Envoy stats, so alert on `envoy_server_memory_allocated` and `envoy_server_memory_heap_size` (see `gateway.namespace` when Higress runs in another namespace). `container_memory_working_set_bytes` is a kubelet/cAdvisor metric and is only available from a cluster-level Prometheus. If memory trends toward the limit during normal operation, raise `higress-core.gateway.resources.limits.memory` — do not wait for the first OOMKill.
- **Gateway availability.** The default is `2` replicas (`higress-core.gateway.replicas`). Each holds the full routing configuration. More replicas distribute concurrent requests. When `higress-core.gateway.service.externalTrafficPolicy` is `Local`, send requests only to nodes with a ready local gateway endpoint. A LoadBalancer service provides `healthCheckNodePort` for this purpose. For NodePort, configure a separate check on the external load balancer.
- **The memory limit is the lever against OOM.** The sub-chart ships a CPU-utilization HPA. It smooths request load; it does **not** protect against OOM, because gateway memory grows with connection count and request size rather than CPU. Always size memory limits with headroom even when autoscaling is on.
- **The HPA overrides `replicas`.** With `higress-core.gateway.autoscaling.enabled=true` the Deployment no longer takes `replicas`, and the sub-chart's `autoscaling.minReplicas` defaults to `1`, so enabling the HPA alone lets the gateway scale down to one pod. Set `autoscaling.minReplicas` to at least `2` whenever the HPA is on.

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

#### Sizing for Image Requests

Route and connection load is the steady part of the footprint; what makes it spike is request size. The gateway plugins that inspect or rewrite the request each buffer the whole request body, so memory scales with the request bytes in flight — concurrency multiplied by body size. Requests carrying base64-encoded images are the common way to get there: each image costs 1.33× its file size inside the JSON.

The figures below come from one gateway pod (2 CPU / 4Gi) with the default TokenFlash plugin chain, a mock upstream and 60 seconds of streaming load per case, each case started from a fresh pod. They are an order-of-magnitude reference, not a sizing formula:

| Images | Request body | Concurrency | In flight | Memory above idle |
|---|---|---|---|---|
| 1 | 1.3 MB | 64 | 85 MB | about 0.1 GiB |
| 8 | 10.7 MB | 4 | 43 MB | about 0.2 GiB |
| 32 | 42.7 MB | 4 | 171 MB | about 1.8 GiB |
| 32 | 42.7 MB | 16 | 683 MB | **OOMKilled** |

Cost per request grows faster than the body itself, and the memory is not returned promptly once the load ends, so budget on bytes in flight rather than on request count. For a 4Gi pod keep request bodies in flight below roughly 200 MB, or raise `higress-core.gateway.resources.limits.memory` (8Gi is a reasonable starting point for multi-image traffic); additional replicas help here as well, since they split the requests.

For further Higress customization, refer to the [Higress Helm documentation](https://higress.cn/en/docs/latest/ops/deploy-by-helm).

### Connecting Workers Directly to the Server

Workers talk to the server for registration, heartbeats, and model/instance watches (and, in `tunnel` proxy mode, a persistent WebSocket). This control traffic is separate from client inference traffic and **should not pass through the Higress gateway** — otherwise a gateway restart or OOMKill also severs every worker connection at once.

The chart wires this correctly for chart-managed workers: with `worker.enabled=true` and no `worker.serverURL`, workers register against the server's in-cluster Service (`http://<release>-server.<namespace>.svc:<server.apiPort>`), bypassing the gateway entirely. When you set the address yourself, prefer the ClusterIP Service (`<release>-server-cluster-ip`) over that headless one: the headless name resolves to pod IPs that can go stale when the server fails over.

The path to check is a cluster registered through **Register Cluster** (or any worker started with `--server-url`). The registration manifest takes its `worker.serverURL` from the server, which resolves the cluster's own **Server URL** first, then `server_external_url`, then the request host — so unless the cluster has an override, it is the server's *external* URL. On a Helm deployment that is usually the ingress address, i.e. the Higress gateway. In that layout, a gateway OOM has a blast radius beyond dropped requests:

- All workers lose their server connections at once. In `tunnel` mode every in-flight inference stream relayed over the tunnels is cut, and the tunnel client reconnects with exponential backoff (1s up to 60s, with jitter). In `direct`/`worker` modes there is no tunnel, but the model and instance watches are long-lived HTTP streams that are cut as well and re-established with a mass reconnect and re-list; heartbeats are periodic calls that simply fail and retry on their next interval.
- If the outage outlasts the heartbeat grace period (`TOKENFLASH_WORKER_HEARTBEAT_GRACE_PERIOD`, default 150s), workers are marked offline and their model routes are withdrawn — model services become unavailable even though the inference processes are still running.

To decouple the control path from the gateway, point workers at an address that reaches the server directly:

- **Register Cluster clusters:** set the cluster's **Server URL** to a direct address — the in-cluster Service when the workers run in the server's cluster, otherwise a dedicated NodePort/LoadBalancer on the server Service — then fetch and re-apply the registration manifest. Do this on the cluster, not with `helm upgrade --set worker.serverURL=…`: the bootstrap Job re-installs the worker release from the server-rendered values the next time the manifest is applied, and the gateway URL comes back. Do not add a second worker-only release next to the manifest-managed one either; that gives duplicate worker DaemonSets (whose pods stay Pending under the `hostNetwork` port anti-affinity) and a second operator.
- **Workers outside Kubernetes:** start them with `--server-url` pointing at the direct address.
- **Worker-only Helm release.** For a manual install in the same namespace, set `imagePullSecret.create: false` if the image pull secret already exists. Set `registrationTokenSecretName` to a Secret provisioned for the target cluster, such as `registration-token`. It must contain `TOKENFLASH_TOKEN`. A server-only install does not create this Secret. Keep the server and gateway disabled in the worker release. Skip this step for clusters managed by the registration manifest.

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

The gateway then carries only client inference traffic, and a gateway restart no longer touches worker registration, heartbeats or watches. See [Worker Connection Modes](../user-guide/cluster-management.md#worker-connection-modes) for the proxy modes themselves.

### Isolating Watch Requests in Higress

Long-lived Watch streams to the server's `/v2` API used to ride the gateway's `/` route, where every request creates a context in each inference Wasm filter. A context pins the Wasm VM generation it was created in, so Higress could not release old VMs while a stream was open. The server now isolates `GET` requests under the `/v2` prefix from those filters by default: it creates a `<release>-api` Ingress (`/v2`, `pathType: Prefix`) next to its main Ingress and an EnvoyFilter that disables the inference Wasm filters on that route. Authentication and request header cleanup stay enabled; existing streams keep their original route until they reconnect.

The server's `gateway_watch_isolation` setting (`--gateway-watch-isolation`, `TOKENFLASH_GATEWAY_WATCH_ISOLATION`) controls it:

- `auto` (default): enabled when the gateway is Higress 2.2.8 or newer. The version is read from the `app.kubernetes.io/version` label on the `higress-config` ConfigMap, then the `higress-gateway` Deployment, in the gateway namespace; the embedded gateway uses its bundled version. If the version cannot be determined, the isolation is off and the server logs why.
- `on`: enabled regardless of the gateway version. Use it only on a gateway known to honor a per-route `FilterConfig.disabled`; an older Envoy rejects the whole route configuration.
- `off`: the resources are not created, and any created earlier are deleted.

For a server older than this one, `gateway.watchIsolation.enabled=true` on the server release remains the manual switch. It requires `higress-core.global.enableIstioAPI=true` and creates a `<release>-watch` Ingress that matches only new `GET` requests with `watch=true` on the exact paths `/v2/models`, `/v2/model-instances`, `/v2/model-files`, `/v2/inference-backends`, `/v2/benchmarks`, and `/v2/cache-service-instances`, plus a `<release>-watch-disable-ai-wasm` EnvoyFilter that skips ten inference Wasm filters. Before enabling it, check Helm ownership if you manually created those resources.

### Pulling Images From a Private Registry

To pull the TokenFlash server/worker, higress-plugins, and bundled higress-core gateway/controller/pilot images from a mirrored private registry, override `global.hub`:

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace
```

`global.hub` is also passed to the server as `TOKENFLASH_SYSTEM_DEFAULT_CONTAINER_REGISTRY`, ensuring inference engine images (e.g. vLLM, llama.cpp) are pulled from the same registry.

If you enable Promtail or the Higress built-in Plugin Server, configure their
[private image repositories separately](./air-gapped.md#optional-higress-images-for-helm).

To supply pull credentials for the TokenFlash workloads, the chart can create a `docker-registry` Secret named `tokenflash-image-pull-secret`:

```bash
helm install tokenflash-server ./tokenflash-chart \
  --set-string global.hub="${TOKENFLASH_REGISTRY:?}" \
  --set-string image.tag="${TOKENFLASH_IMAGE_TAG:?}" \
  --namespace tokenflash-system --create-namespace \
  -f "${TOKENFLASH_PULL_VALUES:?}"
```

To reference your own pre-existing Secrets instead, replace `global.imagePullSecrets`:

```yaml
global:
  imagePullSecrets:
    - name: my-existing-secret
```

## Chart Parameters

The most commonly used parameters are listed below. For the complete and authoritative list, see the chart's `charts/tokenflash-chart/values.yaml` and `charts/tokenflash-chart/README.md`.

| Parameter                              | Default                  | Description                                                                |
| -------------------------------------- | ------------------------ | -------------------------------------------------------------------------- |
| `debug`                                | `false`                  | Enable debug mode.                                                         |
| `registrationToken`                    | `null`                   | Worker registration token; a random one is generated and reused if `null`. |
| `clusterDomain`                        | `cluster.local`          | Kubernetes cluster service domain suffix.                                  |
| `global.hub`                           | `docker.io`              | Container registry host; override for a private registry.                  |
| `global.imagePullSecrets`              | `[tokenflash-image-pull-secret]` | Image pull Secrets attached to all pods and propagated to sub-charts. |
| `global.nodeSelector`                  | `{}`                     | Default nodeSelector for every component; replaced by component-level value. |
| `image.repository`                     | `tokenflash/tokenflash`      | Image repo with namespace; final ref is `{global.hub}/{repository}:{tag}`. |
| `image.tag`                            | `null`                   | Image tag; defaults to the chart's `appVersion`.                           |
| `image.pullPolicy`                     | `IfNotPresent`           | Image pull policy.                                                         |
| `imagePullSecret.credentials.registry` | `docker.io`              | Registry host used when the chart creates the pull Secret.                 |
| `imagePullSecret.credentials.username` | `null`                   | Registry username; creates the Secret when set with password.             |
| `imagePullSecret.credentials.password` | `null`                   | Registry password; creates the Secret when set with username.             |
| `server.ingress.hostname`              | `null`                   | Ingress hostname for the server.                                          |
| `server.ingress.tls.cert`              | `null`                   | Ingress TLS certificate (PEM); enables HTTPS when set with key.           |
| `server.ingress.tls.key`               | `null`                   | Ingress TLS private key (PEM).                                            |
| `server.externalDatabaseURL`           | `null`                   | External database connection string (PostgreSQL or MySQL).                 |
| `server.dataVolume.hostPath`           | `null`                   | Host path for the server data volume; uses hostPath instead of a PVC.      |
| `server.dataVolume.size`               | `100Gi`                  | Server data volume size (PVC).                                            |
| `server.apiPort`                       | `30080`                  | API service port.                                                         |
| `server.metricsPort`                   | `10161`                  | Server metrics port.                                                      |
| `server.environmentConfig`             | `{}`                     | Extra environment variables for the TokenFlash server.                      |
| `server.nodeSelector`                  | `{}`                     | Server pod nodeSelector; replaces `global.nodeSelector` when non-empty.    |
| `gateway.ingressClassname`             | `higress`                | Higress IngressClass name; enables in-cluster gateway mode when found.     |
| `gateway.watchIsolation.enabled`       | `false`                  | Manual Watch isolation for servers that do not isolate the `/v2` route themselves; see [Isolating Watch Requests in Higress](#isolating-watch-requests-in-higress). |
| `higress-core.enabled`                 | `true`                   | Deploy the bundled Higress gateway; disable if already installed.          |
| `higress-core.gateway.replicas`        | `2`                      | Higress gateway replica count; keep >= 2 for availability.                 |
| `higress-core.gateway.resources`       | limits `4` CPU / `4096Mi` | Gateway resources; limits raised over the sub-chart defaults. See [Sizing the Higress Gateway](#sizing-the-higress-gateway). |
| `higress-core.gateway.autoscaling.enabled` | `false`              | CPU-based HPA for the gateway; does not prevent OOM — size memory limits regardless. |
| `higress-core.gateway.autoscaling.minReplicas` | `1`                      | Minimum replicas while the HPA is on. The HPA overrides `replicas`; keep this >= 2. |
| `worker.serverURL`                     | `""`                     | Server address workers register with; empty uses the in-cluster server Service. Avoid routing it through the gateway. |
| `worker.enabled`                       | `false`                  | Render worker DaemonSets.                                                 |
| `worker.gpuVendors`                    | `[nvidia]`               | GPU vendors; one DaemonSet per vendor plus the CPU DaemonSet.              |
| `worker.cpuEnabled`                    | `true`                   | Render the CPU worker DaemonSet; `false` requires a GPU vendor.            |
| `worker.nodeSelector`                  | `{}`                     | Base worker nodeSelector; replaces `global.nodeSelector` when non-empty.   |
| `worker.port`                          | `10150`                  | Worker service port.                                                      |
| `worker.metricsPort`                   | `10151`                  | Worker metrics port.                                                      |
| `worker.dataDir`                       | `/var/lib/tokenflash`      | Host path mounted at `/var/lib/tokenflash` inside each worker pod.           |
| `worker.environmentConfig`             | `{}`                     | Extra environment variables for the TokenFlash worker.                      |

## Uninstallation

Before removing a release, confirm the context, namespace, release name, owners and backups. The following commands only list resources. Skip checks for resource types that are not installed.

```bash
kubectl config current-context
helm list -A
kubectl get pvc -n tokenflash-system
kubectl get instances.worker.tokenflash.ai -A
kubectl get workloads.kueue.x-k8s.io -A
```

1. While the controllers are available, stop new submissions and drain only the target workloads. Check tenant namespaces for `Instance` and `Workload` resources that still belong to this installation.

2. If removing the operator, stop the dedicated worker and device controllers after draining workloads, keeping Kueue running. For resources owned solely by this release, clear dependencies in this order: `LocalQueue`, `ClusterQueue`, `AdmissionCheck`, `ResourceFlavor`. Wait for finalizers to finish. If deletion stalls, restore the responsible controller and inspect the events.

3. Inspect each release separately. The worker release `tokenflash` and server release `tokenflash-server` can be in different namespaces. Use `helm uninstall` only for a verified target after reviewing the preview. Replace the sample names with the actual names.

```bash
helm uninstall tokenflash -n tokenflash-system --dry-run
helm uninstall tokenflash-server -n tokenflash-system --dry-run
```

Preserve shared Kueue, NFD and Higress resources. Check for webhooks and API services still in use. Deleting a CRD removes all its objects across the cluster. Keep the namespace and server PVC (for example `tokenflash-data-dir-tokenflash-server-server-0`) for a reinstall. With a `Delete` reclaim policy, deleting the PVC may also delete the underlying data.
