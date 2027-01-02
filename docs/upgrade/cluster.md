# Upgrade a Cluster Deployment

Set `TOKENFLASH_IMAGE` to the full image reference you built or verified, including the exact tag or digest. Check for an existing local copy before pulling it. Use the same version on the server and workers.

TokenFlash organizes worker nodes into [clusters](../user-guide/cluster-management.md). This page covers upgrading the worker deployment of a cluster after the TokenFlash server has been upgraded.

!!! note

    1. Upgrade the TokenFlash **server** first (see [Upgrade via Docker](docker.md) or [Upgrade via Helm](helm.md)), then upgrade the cluster deployments.

    2. Upgrade a worker to the **same version** as the server. Do not mix a `main`(dev) or release candidate(rc) worker image with a stable server.

The upgrade procedure mirrors how the cluster was originally deployed (see [Cluster Management](../user-guide/cluster-management.md)): re-run the deployment for a Docker cluster, or re-apply the manifests for a Kubernetes cluster, using the new image.

## Docker Cluster

Workers in a Docker cluster run as containers started by the `docker run` command from the cluster's **Add Worker** step. Upgrade each worker by pulling the new image, removing the old container, and recreating it with the **same arguments and volumes** as before:

After draining each worker, recreate it with the command generated for its cluster. Preserve the worker name and data volume. Check the registered server URL. Never reuse an expired cluster token. This command checks the target image without stopping the worker.

```bash
docker image inspect "${TOKENFLASH_IMAGE:?}" --format "{{.Id}}" || docker pull "${TOKENFLASH_IMAGE:?}"
```

!!! tip

    You can obtain an up-to-date `docker run` command for the target version from the TokenFlash UI: on the **Clusters** page, open the cluster's **Add Worker** step and copy the generated **Run command**.

### Enable Tracing on Existing Docker Workers

With built-in Tempo enabled on the Server, upgraded Docker Workers automatically forward traces through the authenticated Server API without exposing port `4317`. Built-in Tempo requires mutual TLS between the Server and Tempo.

To switch to an external receiver, first recreate the Server container with `TOKENFLASH_TRACE_OTLP_ENDPOINT=<server-reachable-host>:<port>` and leave `TOKENFLASH_TRACE_INGEST_URL` unset. Then recreate each Worker container with `-e TOKENFLASH_TRACE_OTLP_ENDPOINT=<worker-reachable-host>:<port>`, keeping its existing Worker name and data volume to preserve its identity.

Restart existing model instances after upgrading so they receive instance-scoped trace credentials.

## Kubernetes Cluster

Workers in a Kubernetes cluster are deployed as DaemonSets, managed by the TokenFlash Operator, from the manifests applied during cluster registration. To upgrade, re-apply the manifests generated for the new version:

1. Go to the **Clusters** page and find the Kubernetes cluster you want to upgrade.
2. Click the ellipsis button in the operations column, then select **Register Cluster**.
3. Follow the steps to the **Run command** step and copy the generated command.
4. Run the command in an environment where `kubectl` is installed and `kubeconfig` is configured for the target cluster. This re-applies the updated manifests, and the Operator rolls the worker DaemonSets to the new version.

Once the worker pods reach `Ready`, the cluster is running the new version.

For a Worker-only Helm release, reapply the generated registration configuration or set `tracing.endpoint` to the receiver address that the Workers and inference containers can reach. Configure log export separately through `logging.endpoint`. See [Configure Helm](../user-guide/observability.md#configure-helm).

## Cloud Provider Cluster

For cloud-provisioned clusters (e.g. DigitalOcean), each worker node is bootstrapped by cloud-init, which writes the worker config to `/var/lib/tokenflash/config.yaml` and starts a `tokenflash-worker` container via `/opt/tokenflash-run-worker.sh`. To upgrade an existing node, SSH into it and recreate the container with the new image, reusing the same config and volumes:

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

    So that **newly provisioned** nodes (e.g. from scaling up a worker pool) come up on the new version too, also update the cluster's image configuration in the UI. See [Cluster Management](../user-guide/cluster-management.md#operating-worker-pools).
