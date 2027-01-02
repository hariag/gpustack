<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/wordmark-dark.svg">
    <img alt="TokenFlash" src="docs/assets/wordmark.svg" width="300">
  </picture>
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <a href="README_CN.md">简体中文</a> ·
  <a href="README_JP.md">日本語</a>
</p>

## Overview

TokenFlash is an open-source GPU cluster manager for AI model serving and GPU instance provisioning. It configures and orchestrates inference engines — vLLM, SGLang, TensorRT-LLM, or your own — and lets you launch SSH-accessible GPU instances on demand. Its core features include:

- **Multi-Cluster GPU Management.** Manages GPU clusters across on-premises servers, Kubernetes clusters, and cloud providers. Supports GPU slicing for model deployments and GPU instances, with configurable VRAM and compute allocations.
- **Pluggable Inference Engines.** Automatically configures high-performance inference engines such as vLLM, SGLang, and TensorRT-LLM. You can also add custom inference engines as needed.
- **Day 0 Model Support.** TokenFlash's pluggable engine architecture enables you to deploy new models on the day they are released.
- **Performance-Optimized Configurations.** Offers pre-tuned modes for low latency or high throughput. Supports prefill/decode disaggregation with independently configurable replicas and resources for each phase. Platform-managed shared KV cache lets compatible deployments and replicas reuse cached prefixes, with L2 storage extending capacity and reuse across nodes. It also includes built-in support for speculative decoding methods such as EAGLE3, MTP, and N-grams.
- **Built-in Benchmarking.** Auto Tune automatically explores concurrency or request rates to find peak throughput or the highest concurrency that meets your service-level objectives (SLOs).
- **GPU Instances.** Launches SSH-accessible GPU instances on demand for development, fine-tuning, and interactive workloads.
- **Enterprise-Grade Operations.** Offers support for automated failure recovery, load balancing, monitoring, authentication, and access control.

## Architecture

TokenFlash enables development teams, IT organizations, and service providers to deliver Model-as-a-Service at scale. It supports industry-standard APIs for LLM, voice, image, and video models. The platform includes built-in user authentication and access control, real-time monitoring of GPU performance and utilization, and detailed metering of token usage and API request rates.

The figure below illustrates how a single TokenFlash server can manage multiple GPU clusters across both on-premises and cloud environments. The TokenFlash scheduler allocates GPUs to maximize resource utilization and selects the appropriate inference engines for optimal performance. Administrators also gain full visibility into system health and metrics through integrated Grafana and Prometheus dashboards.

![tokenflash-v2-architecture](docs/assets/platform-overview.svg)

## Cluster Visibility at a Glance

The GPU Cluster Topology view in [TokenFlash Enterprise](https://www.fanttec.com/) provides a live, bird's-eye view of your entire fleet — every worker, GPU, and model deployment in one place, with real-time utilization, allocation, and health status.

## Optimized Inference Performance

TokenFlash's automated engine selection and parameter optimization deliver strong inference performance out of the box. The following figure shows throughput improvements over default vLLM configurations:

![DeepSeek-V3.2 · 8 × NVIDIA H200](docs/assets/performance-lab/deepseek-v3.2-h200.svg)

For detailed benchmarking methods and results, visit our [Inference Performance Lab](docs/performance-lab/overview.md).

Discover what your deployment can handle with TokenFlash's built-in benchmarking. **Auto Tune** adaptively adjusts load to uncover peak throughput or find the highest concurrency that meets your service-level objectives (SLOs), with detailed throughput and latency charts to guide capacity planning.

![tokenflash-benchmark](docs/assets/benchmark.png)

## Supported Accelerators

TokenFlash supports a wide range of accelerators for AI inference:

- **NVIDIA GPU**
- **AMD GPU**
- **Ascend NPU**
- **Hygon DCU**
- **T-Head PPU**
- **MetaX GPU**
- **MThreads GPU**
- **Iluvatar GPU**
- **Cambricon MLU**
- **Intel GPU**
- **Denglin GPU**

For detailed requirements and setup instructions, see the [Installation Requirements](docs/installation/requirements.md) documentation.

## Quick Start

### Prerequisites

1. A node with at least one NVIDIA GPU. For other GPU types, please check the guidelines in the TokenFlash UI when adding a worker, or refer to the [Installation documentation](docs/installation/requirements.md) for more details.
2. Ensure the NVIDIA driver, [Docker](https://docs.docker.com/engine/install/) and [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html) are installed on the worker node.
3. (Optional) A CPU node for hosting the TokenFlash server. The TokenFlash server does not require a GPU and can run on a CPU-only machine. [Docker](https://docs.docker.com/engine/install/) must be installed. Docker Desktop (for Windows and macOS) is also supported. If no dedicated CPU node is available, the TokenFlash server can be installed on the same machine as a GPU worker node.
4. Only Linux is supported for TokenFlash worker nodes. If you use Windows, consider using WSL2 and avoid using Docker Desktop. macOS is not supported for TokenFlash worker nodes.

### Install TokenFlash

Run the following command to install and start the TokenFlash server using Docker:

For a source installation, use the versioned server and worker image you built or verified in your registry. Set `TOKENFLASH_IMAGE` to its full image reference on each host before running these examples.

```bash
sudo docker run -d --name tokenflash \
    --restart unless-stopped \
    --stop-timeout 60 \
    -p 80:80 \
    --volume tokenflash-data:/var/lib/tokenflash \
    "$TOKENFLASH_IMAGE"
```

Check the TokenFlash startup logs:

```bash
sudo docker logs -f tokenflash
```

After TokenFlash starts, run the following command to get the default admin password:

```bash
sudo docker exec tokenflash cat /var/lib/tokenflash/initial_admin_password
```

Open your browser and navigate to `http://your_host_ip` to access the TokenFlash UI. Use the default username `admin` and the password you retrieved above to log in.

### Set Up a GPU Cluster

1. On the TokenFlash UI, navigate to the `Clusters` page.

2. Click the `Add Cluster` button.

3. Select `Docker` as the cluster provider.

4. Fill in the `Name` and `Description` fields for the new cluster, then click the `Save` button.

5. Follow the UI guidelines to configure the new worker node. You will need to run a Docker command on the worker node to connect it to the TokenFlash server. The command will look similar to the following:

    ```bash
    sudo docker run -d --name tokenflash-worker \
          --restart=unless-stopped \
          --privileged \
          --network=host \
          --volume /var/run/docker.sock:/var/run/docker.sock \
          --volume tokenflash-data:/var/lib/tokenflash \
          --runtime nvidia \
          "$TOKENFLASH_IMAGE" \
          --server-url http://your_tokenflash_server_url \
          --token your_worker_token \
          --advertise-address 192.168.1.2
    ```

6. Execute the command on the worker node to connect it to the TokenFlash server.

7. After the worker node connects successfully, it will appear on the `Workers` page in the TokenFlash UI.

### Deploy a Model

1. Navigate to the `Catalog` page in the TokenFlash UI.

2. Select the `Qwen3.5-0.8B` model from the list of available models.

![deploy qwen3 from catalog](docs/assets/quick-start/quick-start-qwen3.png)

3. After the deployment compatibility checks pass, click the `Save` button to deploy the model.

4. TokenFlash will start downloading the model files and deploying the model. When the deployment status shows `Running`, the model has been deployed successfully.

5. Click `Playground - Chat` in the navigation menu, check that the model `qwen3.5-0.8b` is selected from the top-right `Model` dropdown. Now you can chat with the model in the UI playground.

![quick chat](docs/assets/quick-start/quick-chat.png)

### Use the model via API

1. Navigate to the `Access Control` > `API Keys` page, then click the `Add API Key` button.

2. Fill in the `Name` and click the `Save` button.

3. Copy the generated API key and save it somewhere safe. Please note that you can only see it once on creation.

4. You can now use the API key to access the OpenAI-compatible API endpoints provided by TokenFlash. For example, use curl as the following:

```bash
# Replace `your_api_key` and `your_tokenflash_server_url`
# with your actual API key and TokenFlash server URL.
export TOKENFLASH_API_KEY=your_api_key
curl http://your_tokenflash_server_url/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKENFLASH_API_KEY" \
  -d '{
    "model": "qwen3.5-0.8b",
    "messages": [
      {
        "role": "system",
        "content": "You are a helpful assistant."
      },
      {
        "role": "user",
        "content": "Tell me a joke."
      }
    ],
    "stream": true
  }'
```

## Documentation

Please see the [official docs site](docs/overview.md) for complete documentation.

## Build

[Build and upgrade from source](pack/UPGRADE.md)

## Contributing

Please read the [Contributing Guide](docs/contributing.md) if you're interested in contributing to TokenFlash.

To add hardware support for a model, [contribute a deployment recipe](recipes/CONTRIBUTING.md).

Thanks to all of our contributors!

## License

See the contributors and attribution in [LICENSE](LICENSE).

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at [LICENSE](LICENSE) file for details.

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
