# PD Disaggregation

Prefill/decode (PD) disaggregation splits a deployment into roles that run
separately: **prefill** computes the prompt's KV cache, **decode** generates
tokens from it, and a **router** sits in front and carries each request across
the two. The KV cache moves between them over the network rather than being
recomputed.

The two phases have opposite appetites. Prefill is compute-bound and wants wide
tensor parallelism; decode is memory-bandwidth-bound and wants many concurrent
sequences. A single deployment has to choose one set of parameters for both.
Disaggregating lets each side be sized and tuned for what it actually does, and
lets the ratio between them follow the workload — a prompt-heavy workload wants
more prefill, a long-generation workload more decode.

It also costs something real. A request now crosses the network mid-flight,
there are three roles to keep alive instead of one, and a group is only as
available as its least available role. Disaggregation is worth it when the two
phases genuinely conflict, and not otherwise.

## Dynamo with vLLM or SGLang

| Inference backend | P/D recipe | Catalog example |
| --- | --- | --- |
| **Dynamo** (vLLM) | **NIXL**, or **NIXL + LMCache** | **Qwen3-0.6B** → **Dynamo P/D** |
| **Dynamo SGLang** | **NIXL** | **Qwen3-0.6B-Dynamo-SGLang** |

Selecting either backend enables P/D. The model catalog presets are available
for both Hugging Face and ModelScope and use the standard signed deployment
preview. Both recipes have one CPU-only **Dynamo Frontend** and separate Prefill
and Decode replicas, each on one whole NVIDIA GPU. The Frontend is the only
client entry point. etcd provides discovery; it does not carry inference
requests or KV data. Use the ordinary **SGLang** backend when Dynamo is not
needed.

### Docker Worker setup

- Use a TokenFlash Docker cluster and NVIDIA drivers compatible with
  [Dynamo 1.7.1](https://docs.nvidia.com/dynamo/v1.7.1/reference/compatibility).
  The vLLM image uses CUDA 13.0 and requires the 580 driver branch or newer.
- Make `nvcr.io/nvidia/ai-dynamo/dynamo-frontend:1.7.1` and the matching
  engine image (`vllm-runtime:1.7.1` or `sglang-runtime:1.7.1` from the same
  registry and repository prefix) reachable from eligible Workers.
- Set `TOKENFLASH_DYNAMO_ETCD_ENDPOINTS` in the **Worker process environment** of
  every eligible Worker (for example, `http://etcd.internal:2379`). Set
  `TOKENFLASH_DYNAMO_NAMESPACE_PREFIX` to the same installation-specific
  lowercase identifier on those Workers (for example, `dev-lab`). It must
  start with a letter and contain at most 24 letters, digits, or hyphens.
  Do not put these settings in a model's Environment field.
- Use a dedicated private etcd deployment. Limit access to trusted Worker
  networks; keep etcd, the Dynamo TCP request/response and ZMQ event endpoints,
  and NIXL side channels off public networks. A discovery namespace separates
  registrations, but is not a security boundary. Use a separate trusted
  environment for untrusted workloads. This recipe does not provision etcd.
- Dynamo 1.7.1 requires its HTTP system port to be at most 32767. A
  Worker range that starts above that limit uses a separate Dynamo range
  (32000–32767 by default). Set the Worker process variable
  `TOKENFLASH_DYNAMO_SERVICE_PORT_RANGE` to use a different low range. Leave
  enough free ports for all three roles; permit peer access only on the
  trusted Worker network. Other backends keep their normal Worker range.
- Verify peer connectivity on the Worker service port range and the private
  network used by Dynamo and NIXL. For a local-path model, make the same
  checkpoint available on both GPU Workers. SGLang additionally uses the
  allocated Prefill bootstrap port advertised to Decode through Dynamo.
  A preview can detect Workers reporting invalid local Dynamo settings; it
  does not certify peer reachability, image contents, GPU driver compatibility,
  or matching etcd deployments across Workers.

### Optional: LMCache on vLLM Prefill

Choose **Dynamo + NIXL + LMCache** for the same P/D topology when you want
reusable prompt KV in local CPU memory. Prefill uses Dynamo's PdConnector
with LMCacheConnectorV1 plus a NIXL producer; Decode still consumes KV over
NIXL. The stock 1.7.1 vLLM image cannot load its bundled LMCache CUDA
extension ([upstream issue](https://github.com/ai-dynamo/dynamo/issues/18735)).
Build the pinned Python 3.12 amd64 Prefill runtime from the TokenFlash checkout:

```bash
docker build --platform linux/amd64 -f hack/dynamo-lmcache-runtime.Dockerfile -t dynamo-lmcache:1.7.1 .
```

Make that image available on eligible Workers, then set it as the **Prefill**
role image before resolving the plan. Use a trusted registry and immutable
digest for multi-Worker deployments. The runtime imports its CUDA extension
and vLLM compatibility adapter before starting, rather than silently falling back. Do
not enable or expose the standalone LMCache frontend with this pinned wheel.
This recipe
adds 1 GiB of reserved host RAM per Prefill replica for the in-process cache.
It does not provision
a shared LMCache server, durable storage, or a cross-tenant cache. The plain
NIXL recipe stays the default and does not enable LMCache.

For a cache test, prime a long reusable prefix, evict or clear its GPU prefix
cache without restarting the Prefill process, then repeat it. Verify an
increase in Prefill's LMCache retrieved-hit token counter and the expected
NIXL transfer on Decode. A vLLM prefix-cache hit alone is not evidence of
a CPU-cache read.

### Monitoring

TokenFlash keeps native metrics from the Dynamo Frontend and both engine roles,
labelled by deployment and role. Selected engine gauges and transfer metrics
also use TokenFlash metric names. Router attempts and individual engine events
are not client completions, so do not add them to gateway request or token
totals. Use the vLLM LMCache metrics to verify local CPU-cache reads, not
Dynamo router overlap estimates. The Router request-rate card maps HTTP
requests accepted by Dynamo Frontend, not the router's internal admission
attempts.

For KV-aware routing, test with at least two eligible Prefill workers. Warm
different long prefixes on the two workers, then send new requests sharing
each prefix without pinning the worker. Use request-correlated selection logs
to verify both directions. A one-worker deployment can demonstrate cache
reuse but cannot verify worker choice.

For Dynamo, TokenFlash's cache cards read Prefill only: vLLM's hit and query
token counters (local and, when available, external separately) or SGLang's
reported per-source prefix-cache ratio. An absent counter or no lookup
traffic is not a measured zero. Use same-window counter deltas under an
isolated, completed single-output workload. Dynamo Frontend's native
routing telemetry distinguishes its estimate from worker-reported reuse;
filter to the Prefill phase rather than combining both P/D attempts. Verify
LMCache CPU hits separately with native Prefill retrieval metrics. Decode's
same-request NIXL bytes do not prove a cache hit across requests.

For a source installation outside the packaged TokenFlash container, provide a
Prometheus URL to the server, enable the server and Worker exporters, and
configure the collectors to scrape both. Use `--metrics-listen-address` to
bind each exporter to a trusted interface; for a single host, use loopback.
A native TokenFlash ingress (gateway disabled) aggregates latency only from
successful completed responses, and TTFT only after a streaming output event.
Higress installations keep using their gateway metrics.

For **Request Tracing**, configure the server's OTLP endpoint and Tempo query URL.
With authenticated Worker trace ingest and compatible stock images, the Dynamo
Frontend propagates context and the Python engines can export engine spans.
The native Dynamo Rust exporter does not supply TokenFlash resource identity.
Derived LMCache Prefill images are not trusted by default. A Worker
administrator can set TOKENFLASH_DYNAMO_TRUSTED_LMCACHE_TRACE_IMAGE to one
verified, registry-qualified image manifest digest, and reference the
identical digest on the LMCache Prefill role. A tag, a local image ID, a
model-provided override, and a different digest are not accepted. Verify
the derived image's provenance before trusting it and use an independently
scoped test deployment to validate the full trace. An ingress trace does
not prove it contains a Prefill or Decode timing span.

### Current support boundary

These recipes are for text P/D on Docker with whole NVIDIA GPUs, one GPU per
engine replica. The SGLang recipe uses SGLang's own NIXL bootstrap mechanism.
It does not run the vLLM LMCache connector. Aggregated Dynamo, E/P/D, Dynamo
Operator-managed Kubernetes, and TensorRT-LLM are not provided by these
TokenFlash recipes. The exact upstream SGLang reference is the
[Dynamo 1.7.1 SGLang P/D example](https://github.com/ai-dynamo/dynamo/blob/v1.7.1/examples/backends/sglang/launch/disagg.sh).

### First deployment and smoke test

Use a small text model such as Qwen3-0.6B and a 1 Prefill / 1 Decode ratio.
Open the deployment preview and confirm the resolved plan before saving.
Allow all three roles to reach Running. From the TokenFlash Playground or the
authenticated gateway, send a non-streaming request and a streaming request to
`/v1/chat/completions` using the deployment name. For the streaming request,
include `stream_options: {"include_usage": true}` and check for non-empty
generated output, a usage record, and the final SSE `[DONE]` marker.

Confirm the Frontend has no GPU allocation and both GPU roles have one card.
For actual P/D evidence, check Decode-side NIXL counters during a cold-prompt
request; an HTTP success or a listing in `/v1/models` alone is not proof of
KV transfer. Stop the deployment to verify its three workloads are removed.
The separately provisioned etcd is not deleted by TokenFlash.

## When it helps, and when it does not

Three questions decide it:

1. **Do prefill and decode want different parameters?** If a single set of
   engine parameters serves both phases acceptably, disaggregation adds
   machinery without adding throughput.
2. **Is the prompt-to-generation ratio far from 1:1?** The gain comes from
   sizing the two sides independently, which only pays when they are
   differently loaded.
3. **Is the KV transfer fast enough?** The prompt's KV cache crosses the network
   on every request. On a slow or shared link, transfer time replaces the
   prefill time you saved.

A single GPU, or a workload whose prompts and generations are both short, will
usually be faster without it.

## Deploying a disaggregated model

1. Deploy a model as usual, then expand the **PD Disaggregation** section and turn it
   on.
2. Choose a **Transport** mode. A mode is one complete recipe — engine, KV connector
   and router — so the connector, its handshake variables and its ports are all
   decided by this one choice and none of them appear in the form. The available
   modes depend on the backend; a mode built for another engine is shown
   disabled with the reason.
3. Set each role's **replicas**. This is the ratio: 2 prefill and 1 decode is a
   2P1D group.
4. Override per-role settings where the two sides differ. Every field left
   inheriting takes the deployment-level value, so only the differences need
   typing.
5. Save.

### Independent role backends

Prefill, Decode and Router can each use a different backend, version and image.
**Deployment defaults** means the backend settings at the top of the deployment form.

**Inherit or configure a role separately**

- Keep **Inherit deployment** to follow the deployment's backend, version and image.
- To configure one role separately, select a backend in that role. Its backend, version, image and command are then a separate set of settings. Later changes to the deployment defaults do not change this set.

For example, Prefill and Decode can keep using vLLM while Router uses a backend you registered for routing.

**Which setting takes priority?**

After selecting a backend for a role, use these rules. In a priority list, the first available value wins.

| Setting | Rule |
| --- | --- |
| Version | Use the role's selected version. **Auto** lets that role's backend choose a version; it does not use the deployment's version. |
| Image | Image entered for the role → image configured for its backend/version → compatible TokenFlash runner image. An image you enter is identified by its own tag or digest. |
| Prefill / Decode command | A command entered for the role takes priority. Otherwise, TokenFlash uses the selected inference backend's normal startup behavior. |

Select **Custom** to provide an image directly. Prefill and Decode also need an execution command. Router uses the command priority below.

**Router command priority**

TokenFlash checks these sources in order and uses the first available command:

1. The execution command entered for the Router role.
2. The execution command defined for the version selected on Router.
3. The default execution command of the backend selected on Router.
4. The Router command generated by the PD recipe.

Items 2 and 3 come from the backend selected on Router itself. The same order applies to built-in, community and user-registered backends. Changing only the Router image keeps this command priority. If none of these sources provides a command, the deployment cannot be saved.

**Backend parameters and environment variables**

These are configured separately from the backend, version, image and command:

- **Parameters:** a Prefill or Decode role's own list replaces the deployment's list. Router uses its own parameter list and appends it to the Router command. Backend default parameters are filled into the form when selecting a backend; the saved role list determines what is passed at startup.
- **Environment variables.** When the deployment defines environment variables, each role offers an environment mode. New roles default to **Inherit and override**.
    - **Inherit and override** (`env_mode: merge`) combines deployment and role variables. The role value wins for each matching key.
    - **Use only role variables** (`env_mode: replace`) uses the role's own map. An empty role map supplies no user variables.

    The selected mode stays saved when the deployment has no environment variables and the selector is hidden. With `env_mode` omitted or `null`, a role's `env: null` inherits the deployment map. An explicit map, including `{}`, replaces it.

    Backend defaults loaded into the Prefill and Decode forms are saved as role values. Router uses the effective role environment first. The selected backend version, backend defaults, and applicable PD recipe defaults supply missing variables in that order.

The backends and versions used by Prefill and Decode must meet the selected PD recipe's requirements. Any image you provide must contain the required startup program and support the matching connector protocol.

### Runtime Router command templates { #runtime-router-command-arguments }

A role or backend command owns every flag; TokenFlash fills runtime data after P/D is ready and does not append recipe flags. If neither provides a command, the PD recipe supplies its default command and membership policy. Data templates also work in the `custom` PD mode.

- `{{worker_ip}}` is this Router’s Worker IP; `{{port}}` is its allocated serving port; `{{ports.prometheus}}` is a named port when the recipe allocates it.
- `prefill` / `decode` contain all ready endpoints in the current group, in stable address order. Each entry has `ip`, `port`, `url`, `ports`. Named ports are per endpoint, for example `{{p.ports.bootstrap}}`.
- `prefill_urls` / `decode_urls` are URL lists that support `join`.

With two prefill and two decode endpoints, each loop below produces two sets of flags. Change the flags or bind address to match your binary. A vLLM NIXL example:

```text
vllm-router --vllm-pd-disaggregation --kv-connector nixl
  --host 0.0.0.0 --port {{port}}
  --prometheus-host 0.0.0.0 --prometheus-port {{ports.prometheus}}
  {% for p in prefill %}
    --prefill {{p.url}}
  {% endfor %}
  {% for d in decode %}
    --decode {{d.url}}
  {% endfor %}
```

For a binary accepting comma-separated endpoint lists:

```text
my-router --listen {{worker_ip}} --listen-port {{port}}
  --prefill-endpoints "{{prefill_urls | join(',')}}"
  --decode-endpoints "{{decode_urls | join(',')}}"
```

Only variable values, single-level loops over the endpoint/URL lists, and joining URL lists with a literal separator are supported. Unknown names and unsupported syntax are rejected on save; unavailable named ports fail startup. Arbitrary calls, imports, conditionals, nested loops and other filters are unavailable. Newlines separate arguments; this is an argv template, with no implicit shell execution. Substituted values remain atomic even when they contain spaces or quotes.

Templates can reference explicitly configured environment values such as `{{ROUTER_CONFIG}}`. The Router uses the effective environment determined by its environment mode, with catalog defaults applied at lower priority. Template runtime variables take precedence when names overlap.

A Router inheriting the deployment configuration reuses its image/version but never its inference command, in any PD mode. An independently selected backend supplies its version-level `run_command` or `default_run_command`; its configured entrypoint and command retain their normal argument semantics. A role-level `run_command` is a complete invocation and overrides that entrypoint. If no command source is available, including in `custom` PD mode, the deployment is rejected with a missing-command error.

Command literals follow POSIX quoting rules. Use single quotes around regular expressions or paths containing backslashes to preserve them, as in this example:

```text
my-router --regex '\d+\s+' --config 'C:\models\router.json' --port {{port}}
```

The original template is saved with the deployment; the rendered command is recorded in the instance configuration snapshot. Commands referencing peer data are rendered again and the Router is recreated when members or their restart generation change. Custom commands without peer references require manual membership updates; TokenFlash does not infer a membership API from flags.

With an explicit Router or deployment image, the complete command overrides the image's application ENTRYPOINT and does not require a shell in the image.

## How a group starts

The order is not incidental and is worth knowing, because it is what you will
see while a group comes up:

1. The prefill and decode instances are created **together**, in one
   transaction. They are also admitted together where gang admission is
   available — a group that starts half-way is a group that cannot serve.
2. Once each of them has a running member, the **router** is created. It is
   created last because its command line contains its peers' addresses, and
   those addresses do not exist until the peers have started.
3. The group's endpoint is registered once the router is up. Only the router is
   registered — the prefill and decode members serve an OpenAI-shaped API on
   their own ports, but neither can answer a whole request alone.

A group therefore reports **Partially ready** for a while before it serves, and
that is the normal path rather than a fault.

### Router CPU placement

TokenFlash compares the Router's CPU request (2 cores by default) with the
Worker's reported CPU capacity, minus other PD Router reservations. A placement
reserves CPU before its container is created. A Worker without CPU capacity
telemetry is not eligible, and assignments from older versions without a CPU
claim start counting when they are placed again.

This is TokenFlash's own resource accounting, not Kubernetes node headroom.
Kubernetes may still reject a Pod with `OutOfcpu`. With **Restart on error**
enabled, TokenFlash keeps the reason. If the Worker supports stop confirmation,
TokenFlash waits for the old Pod to be removed and tries eligible Workers that
have not rejected this Router in the current recovery cycle. After backoff it
can start a new cycle when all eligible Workers have been tried. During a
rolling upgrade, a Worker without stop confirmation still retries locally.

## Reading a group's state

| What you see | What it means |
| --- | --- |
| `Pending` | No member is running yet. |
| **Partially ready** | Members are up and the group still cannot serve — a role with no ready member, or the router's endpoint not yet registered. |
| `Running` | Every role has at least one ready member and the endpoint is registered. |
| `Ratio 2:1 (currently 1:1)` | The group serves, but not at the ratio you asked for. Shown beside the state, not instead of it. |
| Clock icon / Pending configuration change | The running members predate the configuration shown. Stop the deployment and then start it to apply the configuration before scaling a role up. See [Applying a configuration change](#applying-a-configuration-change). |

Being short of the requested ratio is a degradation, not a state: a 3P1D group
running 2P1D still serves, just not at the throughput you sized for.

## Applying a configuration change

Editing a disaggregated deployment saves the change without recreating its
instances. The group is marked as running an older configuration. Apply the saved
configuration by stopping the deployment and then starting it.

This is deliberate. Restarting members one at a time would, for a while, pair a
prefill running the new configuration with a decode running the old one — and
the engines accept that pairing. A mismatched context length, for instance,
completes its handshake, transfers KV successfully, and answers short prompts
correctly; only a prompt longer than the decode side's window fails, after the
prefill work has already been paid for. A wrong answer is worse than a
restart, so the whole group stops before any of it starts again.

Use **Stop** on the deployment and wait for all its instances to be removed,
then use **Start**. Stopping retires the whole group; starting forms a new group
from the saved configuration. Apply the change to the whole deployment so that
Prefill and Decode cannot run configurations from different generations.

While configuration changes are pending, failed group members are not
automatically restarted, even with **Restart on error** enabled. Healthy members
keep running, but the deployment becomes unavailable if a required role has no
ready members. The configuration-change notice explains that automatic recovery
is paused.

Scaling changes each role's instance count without restarting the whole group,
provided no configuration changes are pending. Router behavior depends on the
selected recipe's `router.membership_update` in `pd-modes.yaml`:

| Policy | Shipped recipes | Behavior on scaling or member recovery |
| --- | --- | --- |
| `dynamic` | vLLM NIXL (P/D), vLLM Ascend Mooncake (P/D), SGLang Mooncake/NIXL (`SGLang Model Gateway`) | TokenFlash updates the router through its membership API. |
| `restart` | vLLM Mooncake, SGLang Mooncake/NIXL (`sgl-router`, default on SGLang `>=0.5.23`), vLLM NIXL (E/P/D), vLLM Ascend Mooncake (E/P/D) | TokenFlash replaces the router after added GPU members are ready, refreshing startup peers and bootstrap metadata. Removed or restarted members trigger a refresh as soon as both sides have a usable peer. Surviving GPU instances keep running, but service is briefly unavailable and in-flight requests may fail. |
| `manual` | Custom | The operator updates router peers and bootstrap metadata and restarts the router when necessary. |

A static user-supplied Router command uses manual membership management.
Runtime argument templates follow the policies described above. The deployment form and replica
editor display the policy of the selected or bound recipe. Instance deletion also warns when
recovery requires router replacement or operator action.

Static router snapshots include instance identity, restart generation, HTTP
address and named ports. A replacement or restart at the same address therefore
still refreshes Mooncake bootstrap metadata. Existing routers without a snapshot
are replaced once when their peers are ready.

**With a saved change still waiting for a stop/start cycle, a role cannot be scaled
up.** A new member would be built from the edited configuration and would then
run beside members that were not, which is the mixed pairing above. The scale
takes effect when you stop the deployment and then start it, along with the
configuration change itself.

Scaling **down** still applies immediately, edit pending or not: losing a
member cannot produce a mismatched pair.

## Using a shared KV cache with it

A disaggregated deployment and a shared KV cache are complementary rather than
alternatives, and TokenFlash combines them for you: attach a cache service as
usual and the two connectors are folded into one configuration the engine
accepts.

Each vLLM role with a cache generates `MultiConnector[PD, Store]`. The wrapper uses
`kv_producer` on prefill and `kv_consumer` on decode. Each child retains the
role required by its transport or store.

| Mode | No cache | In-process cache | Cache service |
| --- | --- | --- | --- |
| `vllm-nixl` (NVIDIA default) | `NixlConnector` | `NixlConnector` + `SimpleCPUOffloadConnector` | Prefill only: `NixlConnector` + LMCache; LMCache only |
| `vllm-mooncake` (NVIDIA) | `MooncakeConnector` | `MooncakeConnector` + `SimpleCPUOffloadConnector` | `MooncakeConnector` + `MooncakeStoreConnector`; Mooncake only |
| `vllm-ascend-mooncake` | Model-selected Mooncake PD connector | PD connector + `SimpleCPUOffloadConnector` | PD connector + `AscendStoreConnector`; Mooncake only |

The in-process `SimpleCPUOffloadConnector` child uses `kv_both` on both roles. Shared LMCache is
supported on prefill only for NIXL. Its MP connector can load a cached prefix
even when MultiConnector assigns the request's load to NIXL; the second async
completion can crash decode ([vLLM #53049](https://github.com/vllm-project/vllm/issues/53049)).
NVIDIA Mooncake Store uses `kv_both` on prefill and `kv_consumer` on decode.
Ascend Store uses `kv_producer` on prefill and `kv_consumer` on decode. These
configurations follow
[vLLM 0.29 Mooncake Store](https://docs.vllm.ai/en/v0.29.0/features/mooncake_store_connector_usage/#disaggregated-prefill-decode-xpyd)
and [vLLM-Ascend 0.23 KV pool](https://docs.vllm.ai/projects/ascend/en/v0.23.0/user_guide/feature_guide/kv_pool.html).

Ascend selects `MooncakeConnectorV1` for standard KV layouts, including Qwen3,
GLM-5 and DeepSeek V3.1, and `MooncakeHybridConnector` for hybrid layouts such
as DeepSeek V4, V4 Flash and V4 Pro. Selection reads the pretrained configuration,
including compressed attention and recurrent layers, rather than the deployment
name. Both roles use the same stored selection. If layout metadata is unavailable,
the hybrid connector handles the standard-layout fallback. TokenFlash retains
that choice for the deployment's model inputs so metadata becoming available
after a member starts cannot make another member use a different connector.

NIXL cache composition uses the real-block contract available from vLLM 0.26.
PD recipes declare supported cache providers and connector settings; they do
not define or check cache-service releases or client-package requirements. Cache providers own
their service and client compatibility. The runner dependency remains at 0.5.4.
Both NVIDIA modes use vLLM 0.27.1 or later as the bundled runner baseline:
those CUDA runners provide `vllm-router` 0.1.15, which runs from the engine's
image. The Ascend mode uses the CANN 0.23 baseline for the same reason. These
floors describe TokenFlash's bundled images, rather than the first upstream
release of each connector.

NVIDIA Mooncake with a shared Store has an additional 0.29 baseline. TokenFlash's
0.29 runners include the rejected-load fix: a Store child must skip a load
assigned to the PD child. MultiConnector passes zero external tokens to an
unselected Store, and the fix checks `can_load` before issuing a pending load.
This also applies to decode-side cache hits. Stock vLLM 0.29 requires that
backport; upstream 0.30 includes it. See the
runner fix.

Attach a service separately on each role that needs it. The dropdown filters
services by mode, provider and role. The API enforces these compatibility rules.
PD engine-version ranges are advisory: selecting an out-of-range built-in engine
version shows a warning for the mode or enabled cache, but deployment and cache
injection are still allowed. Custom versions and explicit images do not show
these warnings.
Startup failures are reported through the instance's status and logs.

Auto currently selects a runner by backend, accelerator runtime and platform;
it does not filter versions by the PD mode or cache composition ranges. SGLang
attaches LMCache through flags and a config file rather than a
vLLM MultiConnector.

NVIDIA Mooncake requires its transfer-engine runtime and RDMA support in the
inference image. TokenFlash runner images also expose Mooncake transfer/expiry
metrics; transfer counters are read on prefill. TokenFlash allocates a unique
prefill bootstrap port and passes
it to the router. With vllm-router 0.1.15, membership changes restart the router
to refresh bootstrap metadata; they may briefly interrupt traffic.

### Tokenizer files for the standalone SGLang Router

The standalone `sgl-router` uses the model tokenizer for prefix matching when
KV Event Routing is enabled. The Router mounts its tokenizer directory
read-only on Docker and Kubernetes.

- For Hugging Face and ModelScope models, the Router Worker downloads the
  tokenizer files into its model cache under `_tokenizers`. These files use a
  separate ModelFile record from the model weights.
- For a `local_path` model, make the model directory available at the specified
  path on each eligible Router Worker. Include `tokenizer.json` and
  `tokenizer_config.json`. The Router runs as UID and GID 1000 and needs
  permission to traverse the directory and read the files. Directory mode
  `0755` and file mode `0644` work with standard ownership. On Kubernetes,
  TokenFlash uses a read-only subpath when the directory is part of the Worker
  volume and a read-only host path for other node-local directories.
- The recipe's `--no-tokenizer` launch skips the model download and tokenizer
  mount.

Update both the Server and Router Worker to use the tokenizer-only download
path for remote models.

## Networking requirements

### On Kubernetes: what the Pods ask the cluster for

A group's members need host networking, hostPort, host IPC and device mounts —
all four at once, which is more than the `baseline` Pod Security Admission
level allows. TokenFlash labels the namespaces it owns accordingly; see
[Namespaces and Pod Security Admission](cluster-management.md#namespaces-and-pod-security-admission)
for what that means on a cluster you brought yourself, including what it does
*not* cover.

### The KV transfer interface

In built-in vLLM NIXL and SGLang NIXL deployments, UCX can pick a container bridge
such as `docker0`, `br-*`, or `flannel.1`. If it advertises an address the peer
cannot reach, the handshake fails. TokenFlash resolves each worker's KV interface
in this order.

1. **KV Transfer Interface** in **Edit Worker**.
2. The worker startup setting (`--kv-transfer-ifname`,
   `TOKENFLASH_KV_TRANSFER_IFNAME`, or `kv_transfer_ifname` in its local YAML).
3. `kv_transfer_ifname` in the cluster's **Worker Configuration** YAML.
4. Automatic detection. If multiple candidate interfaces are found, the
   instance error lists them so you can specify the transfer interface.

TokenFlash treats a value containing only whitespace as unset. At instance startup,
it trims whitespace around each comma-separated entry and passes device names
and ports in their specified order to UCX via `UCX_NET_DEVICES`. Examples include
the Linux interface `ens5f0`, the local RDMA HCA port `mlx5_2:1`, and a
comma-separated device list such as `ens5f0,ens6f0`.

TokenFlash reads the Worker override and cluster default each time a Prefill or
Decode instance starts, including during scale-out or recovery. Running
instances use the device they resolved at startup. Restart the PD deployment to
apply an edit to all its instances.

### Ascend Mooncake networking

In `vllm-ascend-mooncake`, the host-side handshake uses the Worker's registered
IP (`worker_ip`) and the host interface that holds it (`Worker.ifname`). KV data
travels through the NPU-side RoCE ports. TokenFlash mounts the local
`/etc/hccn.conf` into both Prefill and Decode containers.

### Ports

Every role needs its own HTTP port plus the ports its connector requires, and
TokenFlash allocates them from the worker's service port range as contiguous
bands so that two members on one host cannot collide.

The default range holds **64 ports**, which is enough for most deployments but
not for all: a tensor-parallel-8 member using a connector with a per-rank port
consumes nine of them. If you run several such members per host, widen
`--service-port-range`.

!!! warning "Three kinds of port TokenFlash cannot manage"

    Some connectors bind ports that are chosen at run time by the engine and
    are not declared anywhere TokenFlash can read:

    - SGLang's rank port, taken from the host's ephemeral range;
    - Mooncake's per-rank transfer-engine handshake ports;
    - Mooncake's segment ports.

    For these, the value written in a configuration file is **not** the port
    actually bound, so TokenFlash can neither reserve them nor declare them as
    host ports. They have been observed around 15000–17000 and 20000–20800,
    which is why the default service range (40000–40063) does not meet them —
    the separation is what keeps them apart, not any reservation.

    **So do not move `--service-port-range` into those bands.** Measured:
    with a connector port band placed at 20001, a member's own second rank
    tried to bind 20003 and found it already taken by a transfer-engine port
    the engine had chosen for itself moments earlier. The same deployment
    started first try with the band in the default range.

    If a member restarts repeatedly and never reaches `Running`, check its
    engine log for `Address already in use`.

    Port deduplication also only covers one worker process. A second TokenFlash
    worker on the same host, or a container you started by hand, is outside it.

## Constraints

Supported tensor-parallel topologies depend on the engine version, model, and KV
connector. An unsupported topology can fail at startup or during KV transfer.
After both roles start, send an inference request and confirm that Decode
receives remote KV.

Set `TOKENFLASH_SKIP_MODEL_EVALUATION` to a non-empty value such as `1` in the
deployment's top-level `env` to continue the preview after model metadata
evaluation errors. A catalog model spec can supply this value as a default.
Deployment previews still validate inputs, report which roles must span
machines, and estimate resources when possible.

For PD, the flag skips the early accelerator type check. It also skips the
P/D pairing checks when no [engine validation policy](../environment-variables.md#engine-compatibility-checks)
is configured. With a policy, both roles must allow warnings to defer an
engine compatibility check. TokenFlash still validates the deployment structure. Actual scheduling checks worker eligibility and
allocates resources and ports.

By default, TokenFlash checks these settings when saving a deployment.

- **Prefill and decode must declare the same context length.** No engine checks
  this, and a mismatch is invisible until a long prompt arrives.
- **Data type, KV cache data type, block size and KV cache layout must agree**
  between the two sides.
- **A role's engine must be one the chosen mode can configure.** Mixing engines
  across roles requires the `custom` mode, where the connection parameters are
  yours to supply.
- **A disaggregated deployment using the `custom` mode cannot also use an
  extended KV cache.** Every other mode composes the two for you (see
  [Using a shared KV cache with it](#using-a-shared-kv-cache-with-it));
  `custom` injects no connector configuration at all, so there is nothing to
  compose the cache into — write the combined configuration yourself.
- **Scheduled scaling and disaggregation cannot be combined.**

Model evaluation warns when only Prefill or Decode enables multi-token prediction
(MTP) on a hybrid recurrent/attention model with `vllm-nixl` or a Qwen3 Gated
DeltaNet model with `vllm-mooncake`. The engines can start successfully and
then fail on the first KV transfer if their cache layouts differ. Configure
compatible MTP on both roles or disable it on both. You can still submit the
deployment if your runtime supports the pairing. For custom launch settings,
check your runtime's connector requirements.

For `vllm-nixl`, compatibility checks include role-specific environment variables.
`VLLM_KV_CACHE_LAYOUT` accepts equivalent aliases (`NHD`/`LBNHC` and
`HND`/`LBHNC`). On MLA models, `VLLM_MLA_DISABLE` must produce compatible latent
KV representations. NIXL's recurrent-state transfer requires
`VLLM_SSM_CONV_STATE_LAYOUT=DS` on supported runtimes. For chunked local attention,
`VLLM_ALLOW_CHUNKED_LOCAL_ATTN_WITH_HYBRID_KV_CACHE` is checked together with the
HMA flags. Explicit attention backend choices are also compared.

These checks use each role's effective environment according to its environment
mode. Model-dependent checks also use the source configuration. Unknown
configurations, runtime versions and transfer layouts are reported through
`pairing_unverified`.
Network addresses, ports, device names and performance settings may differ between
roles. Experimental layout permutation remains subject to the engine's direction
and HMA restrictions.

## Limitations

- The router runs as a single replica.
- **A `custom` router is deployed exactly as written.** The built-in modes set
  the upstream router's circuit breaker to its default threshold of ten failed
  requests; a router you supply keeps whatever defaults it ships with.
- Routers using the bundled runner image raise their `nofile` soft limit to
  65536, capped by the available hard limit. An explicit `image_name` on the router
  role or inherited from the deployment preserves direct execution so images
  without a shell can start. Configure `nofile` through the container runtime for
  these images.
- **On the vLLM modes, a prefill member that returns errors is not taken out
  of rotation.** The upstream router treats only a transport error as a
  prefill failure, so an HTTP 500 from prefill is logged and the request
  proceeds to decode and returns 200 — measured with a stub prefill failing
  every one of twelve requests, none of which opened the circuit. The SGLang
  modes do feed the breaker. In the deployment’s **Monitoring** tab, compare role metrics over the same interval. Check **KV transfer completion duration** when available, then confirm transfers with Decode counters and engine logs. Router request counts alone cannot establish that Prefill contributed to a request.
- **A member that dies while the group is idle is noticed on the next request,
  not before it.** Detection rides the request path, so with no traffic there
  is nothing to detect on; the router's background sweep runs once a minute.
  The first requests after an idle period are retried and then routed around
  the dead member.
- All members of a group must use the same GPU type; a group mixing card types
  cannot be admitted atomically.
- Roles are limited to prefill, decode and router.
- **Routing policy.** With `--enable-igw`, the `vllm-nixl` and
  `vllm-ascend-mooncake` modes use one global policy for Prefill and Decode.
  Set `--policy` on the Router role to change it. The default is `cache_aware`.
  Use `--prefill-policy` and `--decode-policy` for modes that support separate
  stage policies, including static `vllm-mooncake` and the SGLang modes.

### HTTP 403 on render requests

With `cache_aware`, vLLM Router may ask both Prefill and Decode engines to
render a prompt before routing a `/v1/chat/completions` request. If a vLLM
engine runs without `--enable-scale-out`, its access log may show HTTP 403
for the Router's `POST /v1/chat/completions/render`. Look for
`Scale-out endpoints are disabled` in that engine's startup log to confirm
that the scale-out endpoints are disabled.

The Router classifies this 403 as `preparation_rejected` and skips the
`/tokenize` fallback. Without prompt tokens for prefix scoring, the Router
may choose the least loaded worker for the affected stage. The original
chat request can still succeed.

When both stages use `cache_aware`, the Router's Prometheus counter
`vllm_router_kv_routing_inputs_total{transport="pd_decode",result="preparation_rejected"}`
counts only Decode preparation rejections. It does not identify HTTP status
codes or count Prefill rejections or failed chats.

- If you do not need cache-aware routing and the Router uses a global policy,
  set `--policy round_robin` on the Router role.
- To keep cache-aware routing, consider `--enable-scale-out` on the affected
  vLLM engines. Check access controls first because this flag also enables
  other endpoints.
