# FAQ

## Support Matrix

### Hybrid Cluster Support

TokenFlash supports heterogeneous clusters spanning NVIDIA, AMD, Ascend NPUs, Hygon DCUs, T-Head PPUs, MetaX, Moore Threads, Iluvatar, Cambricon, Intel GPUs and Denglin GPUs, and works across both AMD64 and ARM64 architectures.

### Distributed Inference Support

**Single-Node Multi-GPU**

- [x] vLLM
- [x] SGLang
- [x] MindIE

**Multi-Node Multi-GPU**

- [x] vLLM
- [x] SGLang
- [x] MindIE

!!! tip

    Related documentations:

    **vLLM**: [Distributed Inference and Serving](https://docs.vllm.ai/en/latest/serving/parallelism_scaling/)

    **SGLang**: [Multi-Node Deployment](https://docs.sglang.io/references/multi_node_deployment/multi_node_index.html)

    **MindIE**: [Multi-Node Inference](https://www.hiascend.com/document/detail/zh/mindie/20RC2/envdeployment/instg/mindie_instg_0027.html)

## Installation

### How can I change the registered worker name?

Set `--worker-name` in the worker startup arguments, or `worker_name` in its [configuration file](cli-reference/start.md#config-file). Pick a unique name. Preserve the worker’s existing data volume and registration settings, then check the name shown after it reconnects.

```yaml
worker_name: inference-worker-01
```

### How can I change the registered worker IP?

Automatic address detection is the default. To select a particular address, set `--worker-ip` or the following field in the worker configuration. Replace the example with an address assigned to this host. Verify connectivity after the change.

```yaml
worker_ip: 192.0.2.15
```

### Where are TokenFlash's data stored?

With the default container layout, data is stored at `/var/lib/tokenflash`. The source on the host depends on the mount. For Docker, inspect the actual container mounts. Replace `tokenflash-server` with the running container name.

```bash
docker inspect --format '{{range .Mounts}}{{println .Source "->" .Destination}}{{end}}' tokenflash-server
```

When you [register a Kubernetes cluster](user-guide/cluster-management.md), the reserved volume `tokenflash-data-dir` mounts the host directory at `/var/lib/tokenflash` inside the container. The default host path is also `/var/lib/tokenflash`. Before changing the host path or migrating existing nodes, back up, copy and verify the existing data on each node. Pointing to an empty directory does not move data.

### Where are model files stored?

Downloaded models use the cache on the worker. With the default data directory this is `/var/lib/tokenflash/cache` inside the container. Check the worker mounts and `--cache-dir` setting. A model deployed from a local path uses the selected files directly. Back up and verify any existing cache before changing a mount.

### Can I run multiple TokenFlash workers on the same host?

No. TokenFlash supports only one worker per host (one per Docker daemon or Kubernetes node). Running multiple workers on the same host—including running a standalone worker alongside a server started with `--enable-worker`—is not supported and causes conflicts:

- **Orphan workload cleanup**: Each worker cleans up runtime workloads on the host that are not assigned to itself, which can delete another worker's running model containers.
- **Resource double-counting**: Each worker reports the host's GPUs, CPU, memory, and disk, causing the scheduler to over-allocate shared hardware.
- **Port collisions**: Port reservations only track a single worker process, so workers sharing the host network can collide on service, Ray, and engine ports.

To run the server and a standalone worker on the same machine, start the server without `--enable-worker` and run a single standalone worker. To target specific GPUs on a host, run one worker and use manual GPU selection when deploying models.

!!! note

    For testing purposes only, you can set a large `TOKENFLASH_WORKER_ORPHAN_WORKLOAD_CLEANUP_GRACE_PERIOD` (for example, `99999`) on each worker to delay automatic orphan cleanup, along with separate data directories, ports, and `TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_NAME`. Workloads older than the grace period are still removed, and this setup is not supported for production use.

---

## Managing Models

### How can I deploy the model from Hugging Face?

The server and each target worker need access to the model source. For a trusted mirror set `HF_ENDPOINT` on both. Use a local model path if the files are already available on an isolated network.

```bash
export HF_ENDPOINT=https://models.example.org
```

---

### How can I deploy the model from Local Path?

When deploying models from Local Path, ensure the model path is accessible on the target workers.

If the model is stored on a specific worker, you can use the worker selector to deploy the model to that worker.

Another option is to mount a shared storage across multiple nodes.

The model files must also be mounted into the container, and the host directory and the container mount path must be identical.

When deploying Safetensors models from Local Path, the path **must point to the absolute path of the model directory which contain `*.safetensors`, `config.json`, and other files**.

When deploying GGUF models from Local Path, the path **must point to the absolute path of the `.gguf` file**. For sharded model files, use the absolute path of the first `.gguf` file (00001).

---

### What should I do if the model is stuck in `Pending` state?

1. Inspect the reason shown next to `Pending`. Verify the worker is Ready, matches the selectors and has the requested number of compatible GPUs. Check reservations from other deployments, including instances still downloading.
2. Compare free memory with the requested share on **each selected GPU**. For example, the TokenFlash vLLM selector starts at 90% for `--gpu-memory-utilization` unless overridden. Sufficient free memory alone does not guarantee placement.
3. For a first estimate of a typical LLM with no offloading or adapters, multiply the weight size in GiB by 1.2 and add 2 GiB. Use the deployment preview and engine logs for the actual configuration.

In **Advanced > Backend Parameters**, adjust `--gpu-memory-utilization` only when the model fits in the smaller reservation. A `CUDA: out of memory` error can require more memory, a smaller model or a shorter context. Use `--max-model-len` for vLLM or `--context-length` for SGLang. Both input and output count toward the context limit. For vLLM, `--enforce-eager` can reduce graph memory at a performance cost. See [Built-in inference backends](user-guide/built-in-inference-backends.md).

---

### What should I do if the model is stuck in `Scheduled` state?

Check the assigned worker, image availability and model mounts in the [worker logs](troubleshooting.md#view-tokenflash-logs). Inspect the impact on other running deployments before considering a worker restart.

### What should I do if the model is stuck in `Error` state?

Hover over the `Error` status to view the reason. If there is a **View More** button, click it to check the error messages in the model logs and analyze the cause of the error.

### Why does the model fail to start when using a custom backend version based on the official vLLM image with `PYPI_PACKAGES_INSTALL`?

When deploying a model using a custom vLLM backend version based on the official vLLM image, the model may fail to start if `PYPI_PACKAGES_INSTALL` is used to install additional Python packages.

You may see an error similar to:

```bash
/tokenflash-command-xxxxxxxx: 40: /path/to/your_model: Permission denied
```

This happens because the container starts with a custom command instead of the image’s default entrypoint.

In `Inference Backends` → `vLLM` → **Edit** → **Versions Config**, edit the corresponding version and set Override Image Entrypoint to:

```bash
vllm serve
```

### Why doesn’t deleting a model free up disk space?

This is to avoid re-downloading the model when redeploying. You need to clean it up in **Model Files** manually.

---

## Using Models

### How can I resolve the error: At most 1 image(s) may be provided in one request?

This is a limitation of vLLM. You can adjust the `--limit-mm-per-prompt` parameter in `Edit Model → Advanced → Backend Parameters` as needed. For example, `--limit-mm-per-prompt={"image": 4}` means that it supports up to 4 images per inference request, see the details [here](https://docs.vllm.ai/en/latest/configuration/engine_args/#-limit-mm-per-prompt).

---

## Managing TokenFlash

### How do I use TokenFlash behind a proxy?

Set the proxy environment on the server and workers that need it. Replace the example hostnames and add internal services, cluster domains and local endpoints to `NO_PROXY` as appropriate. If the proxy requires authentication, inject the proxy URL through your secret manager.

```bash
export HTTPS_PROXY=http://proxy.example.org:3128
export HTTP_PROXY=http://proxy.example.org:3128
export NO_PROXY=localhost,127.0.0.1,::1,.svc,.cluster.local
```
