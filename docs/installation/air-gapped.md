# Air-Gapped Installation

TokenFlash can be installed in an air-gapped (offline) environment with no internet access.

Once it is running, it serves this documentation itself — see [Documentation](#documentation) below.

## Prerequisites

### Driver

Ensure your system has the appropriate GPU drivers installed for your hardware.

See the [Installation Requirements](./requirements.md) for details on driver compatibility.

### Container Running Environment

[Docker](https://docs.docker.com/engine/install/) must be installed.

If your system supports a container toolkit, install and configure it as needed (e.g., NVIDIA Container Toolkit, AMD ROCm Container Toolkit, etc.).

### Container Images { #container-images }

Use the TokenFlash CLI to list, transfer and import the container images required for an offline installation. Run the commands on a machine with access to the source registry before moving the images to your isolated environment.

- `tokenflash copy-images`: Sync images from one registry to another
- `tokenflash save-images`: Download images and save them locally
- `tokenflash load-images`: Import images from local packages
- `tokenflash list-images`: Show the manifest of images for the current version

Below are the details on how to use these CLI commands.

- **Copy Images**

Use a registry where your verified server, worker and inference backend images are available. For [Docker Hub](https://hub.docker.com/) or [Quay.io](https://quay.io/), check the publisher, image name and version tag before copying.

To transfer the required container images to your internal registry from a machine with internet access, use the TokenFlash `copy-images` command:

On the connected host, set `TOKENFLASH_IMAGE` to the verified application image and `TOKENFLASH_REGISTRY` to the internal registry. For a registry requiring credentials, point `TOKENFLASH_REGISTRY_ENV` at a protected environment file with `DESTINATION_USERNAME` and `DESTINATION_PASSWORD`. Omit the environment file option when unnecessary. Transfer the application image itself in addition to the packages produced by `save-images`.

```bash
sudo docker run --rm -it --entrypoint "" --env-file "${TOKENFLASH_REGISTRY_ENV:?}" "${TOKENFLASH_IMAGE:?}" \
    tokenflash copy-images \
    --destination "${TOKENFLASH_REGISTRY:?}"
```

If access to `Docker Hub` is slow and your publisher has mirrored the same versions on `Quay.io`, set the source registry to `quay.io`.

```bash hl_lines="3"
sudo docker run --rm -it --entrypoint "" --env-file "${TOKENFLASH_REGISTRY_ENV:?}" "${TOKENFLASH_IMAGE:?}" \
    tokenflash copy-images \
    --source quay.io \
    --destination "${TOKENFLASH_REGISTRY:?}"
```

!!! note

    Keep the same image version when listing, saving and loading packages. Before loading, set `TOKENFLASH_IMAGE` on the disconnected host to the imported image reference.

For more details on `copy-images`, refer to the [CLI Reference](../cli-reference/copy-images.md).

- **List Images**

If you cannot access your internal registry directly, you can first pull the `TOKENFLASH_IMAGE` image and then use `list-images` command to see which images need to be downloaded:

```bash
sudo docker run --rm -it --entrypoint "" \
    "${TOKENFLASH_IMAGE:?}" \
    tokenflash list-images
```

!!! note

    Keep the same image version when listing, saving and loading packages. Before loading, set `TOKENFLASH_IMAGE` on the disconnected host to the imported image reference.

The displayed image list includes all supported accelerators, inference backends, versions, and architectures. If you only need a subset, see the [CLI Reference](../cli-reference/list-images.md) for filtering options.

- **Copy and Load Images**

If your target environment is air-gapped or does not have internet access, you can first download the required images on a machine with internet connectivity, then transfer and load them into the offline environment.

TokenFlash provides the `save-images` and `load-images` commands for this workflow.

**Copy Images**

Run the following command on a machine that can access the internet to download and package the required images:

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

This command downloads all required container images based on the specified platform, backend, and service configuration, and saves them as local packages under the `tokenflash-air-gapped` directory. The example command shows how to apply filtering options to download only a subset of images.

!!! note

    Keep the same image version when listing, saving and loading packages. Before loading, set `TOKENFLASH_IMAGE` on the disconnected host to the imported image reference.

You can adjust the filters to download only the images you need. See the [CLI Reference](../cli-reference/save-images.md) for all available options.

After the download completes, transfer the generated directory to your air-gapped environment using your preferred method (for example, USB drive or internal file transfer).

**Load Images**

On the target machine, load the saved images into the local container runtime:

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

This command imports all image packages from the specified directory into the local Docker daemon, making them available for TokenFlash.

!!! note

    Keep the same image version when listing, saving and loading packages. Before loading, set `TOKENFLASH_IMAGE` on the disconnected host to the imported image reference.

For more details on `load-images`, see the [CLI Reference](../cli-reference/load-images.md).

### Optional Higress Images for Helm

Promtail and the Higress built-in Plugin Server are disabled by default. If
you enable either component in the bundled Higress chart, mirror its image
separately. TokenFlash's `copy-images` and `save-images` commands omit these
images, and `global.hub` alone leaves them on the public Higress registry.

- Mirror `higress-registry.cn-hangzhou.cr.aliyuncs.com/higress/promtail:2.9.4`
  to `myregistry.example.com/higress/promtail:2.9.4`.
- Mirror `higress-registry.cn-hangzhou.cr.aliyuncs.com/higress/plugin-server:2.2.8`
  to `myregistry.example.com/higress/plugin-server:2.2.8`.

Add the settings for the components you use to your Helm values file. This
example enables both:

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

Set Promtail's `repository` to the full repository path and supply the tag
separately. For Plugin Server, the chart appends `/higress/plugin-server` to
`pluginServer.hub` when using the default image name. If your registry
requires authentication, add the pull Secret to
`higress-core.gateway.imagePullSecrets` for Promtail and to
`higress-core.pluginServer.imagePullSecrets` for Plugin Server.

## Installation

After preparing the internal container registry with the required images, you can install TokenFlash in the air-gapped environment.

```diff
 sudo docker run -d --name tokenflash \
     --restart unless-stopped \
     --stop-timeout 60 \
     -p 80:80 \
     --volume tokenflash-data:/var/lib/tokenflash \
     "${TOKENFLASH_IMAGE:?}" \
+    --system-default-container-registry "${TOKENFLASH_REGISTRY:?}"

```

### Pulling Inference Backend Images from a Secure Registry

If your internal container registry requires authentication,  
set the following environment variables when starting the TokenFlash worker to allow it to pull the runner image.

For external registry authentication, set `TOKENFLASH_WORKER_ENV` to a protected environment file containing `TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY_USERNAME` and `TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY_PASSWORD`. Pass it to the worker container.

```diff
 sudo docker run -d --name tokenflash \
     ...
+    --env-file "${TOKENFLASH_WORKER_ENV:?}" \
     "${TOKENFLASH_IMAGE:?}" \
     --system-default-container-registry "${TOKENFLASH_REGISTRY:?}"

```

### Pulling Inference Backend Images from non-default Namespace

If your internal container registry uses a different namespace than the default `tokenflash`,\
set the following environment variable when starting the TokenFlash worker to allow it to pull the runner image.

```diff
 sudo docker run -d --name tokenflash \
     ...
+    --env TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_NAMESPACE="${TOKENFLASH_NAMESPACE:?}" \
     "${TOKENFLASH_IMAGE:?}" \
     --system-default-container-registry "${TOKENFLASH_REGISTRY:?}"
```

For workers managed through a TokenFlash cluster, you can instead set `container_namespace` in the cluster's [Worker Configuration YAML](../user-guide/cluster-management.md#worker-configuration-yaml). This applies the namespace to the default worker, runner, and runtime images, so a separate `image_repo` is unnecessary unless the worker image needs its own repository override.

When `container_namespace` is set, it also applies to other default `tokenflash/*` images resolved by the worker, including `benchmark-runner` and cache service images. Mirror every image required by the workloads you use.

## Documentation

The server carries this documentation and serves it at `/help/`, so an air-gapped environment does not need access to the online site:

```
http://<your_tokenflash_server>/help/
```

It is the same documentation as the online site, at the version the server image was built from, and its search works offline.
