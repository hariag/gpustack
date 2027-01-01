# Troubleshooting

## View TokenFlash Logs

You can view TokenFlash logs with the following commands for the default setup:

```bash
docker logs -f tokenflash
```

## Enable Debug Mode

You can enable the `DEBUG` mode by setting the `--debug` flag when running TokenFlash:

```diff
sudo docker run -d --name tokenflash \
    ...
    tokenflash/tokenflash \
+    --debug
    ...
```

You can also enable TokenFlash's debug mode at runtime by running the following command inside the **server container**:

```bash
tokenflash reload-config --set debug=true
```

`--debug` enables verbose logging without starting Python memory allocation tracing. To enable memory profiling, set `TOKENFLASH_DEBUG_ENABLE_TRACEMALLOC=true` before starting TokenFlash. This setting defaults to `false`, works independently of `--debug`, and requires a restart. Enable it when investigating memory usage, since tracing adds CPU and memory overhead.

## Configure Log Level

The log level endpoints require authentication.

You can configure log level of the TokenFlash server at runtime by running the following command inside the **server container**. Authenticate with an admin API key:

```bash
curl -X PUT http://localhost/debug/log_level \
    -H "Authorization: Bearer <YOUR_API_KEY>" \
    -d "debug"
```

The same applies to TokenFlash workers. Authenticate with the local worker token (defaults to `/var/lib/tokenflash/worker_token`):

```bash
curl -X PUT http://localhost:10150/debug/log_level \
    -H "Authorization: Bearer $(cat /var/lib/tokenflash/worker_token)" \
    -d "debug"
```

The available log levels are: `trace`, `debug`, `info`, `warning`, `error`, `critical`.

## Reset Admin Password

In case you forgot the admin password, you can reset it by running the following command inside the **server container**:

```bash
tokenflash reset-admin-password
```

If you changed the default port using `--port` when starting TokenFlash, specify the TokenFlash URL using the `--server-url` parameter. It must be run locally on the server and accessed via `localhost`:

```bash
tokenflash reset-admin-password --server-url http://localhost:9090
```

## Assist in Accelerators Detection Diagnosis

After successfully deploying the TokenFlash Worker as described in the [installation guide](./installation/requirements.md),\
if the Worker fails to detect any devices,  
please enter the corresponding Worker container, run the following command, and report the results to [TokenFlash](https://github.com/tokenflash/tokenflash/issues).

```bash
time TOKENFLASH_RUNTIME_LOG_LEVEL=debug TOKENFLASH_RUNTIME_LOG_EXCEPTION=1 tokenflash-runtime detect --format json
```

## Assist in Model Deployment Diagnosis

If you experience issues after deploying a model, 
please enter the corresponding Worker container, run the following command, and report the results to [TokenFlash](https://github.com/tokenflash/tokenflash/issues).

```bash
tokenflash-runtime inspect <model instance name>
```

## Tunnel Worker Stays Unreachable After Re-registering on the Same Address

A worker in [tunnel proxy mode](user-guide/cluster-management.md#tunnel-mode-worker-behind-a-firewall-or-nat) shows
`Not Ready` with this message after it was removed and re-registered on the same machine with
the same `--worker-ip`:

```text
Server cannot access the worker's health check endpoint at http://<advertise_address>:<port>/healthz.
Please verify the port requirements in the documentation
```

Heartbeats keep working, and the worker stays in this state until the server restarts.

The server log shows the cause every few seconds, on the `tokenflash.websocket_proxy.message_server`
logger:

```text
[Server] Rejecting client <worker-uuid> claiming CIDRs owned by another client: <ip>/32 (owner <other-worker-uuid>)
```

Each address can be served by one tunnel at a time. The previous worker still holds the claim for
`<ip>`: either its row was deleted while its process kept running, or its tunnel went half-open
(cut off behind NAT without the server noticing) and never reported a disconnect. The `owner` id is
the `worker_uuid` of the worker holding the claim; on a cluster with several servers, run the next
step on the server that worker is connected to.

1. Find the owner by its `worker_uuid`. If it is still listed, remove it in the UI. Removing a worker
   releases its tunnel on every server, and closes the tunnel of its process if that is still running.
2. If the owner is no longer listed, its tunnel is half-open. A server with the tunnel liveness check
   reaps it once the tunnel has been silent for the read timeout; otherwise restart the server.
3. The rejected worker reconnects on its own and goes `Ready`. No restart of the worker is needed.

Rejections with other reasons are logged with other wording, and mean something else:

```text
[Server] Rejecting client <worker-uuid> with invalid claims: [...]
[Server] Rejecting client <worker-uuid> claiming CIDRs outside its addresses: [...]
[Server] Rejecting client <worker-uuid>: its worker is no longer registered
```

The first two are a worker announcing an address or socket path it is not allowed to serve, and
point at a wrong `--worker-ip` or a modified client. The third is a worker whose row was deleted:
its process keeps reconnecting and is refused until it is registered again.

Releases that predate these messages log all of the above as
`Rejecting client <worker-uuid> with out-of-policy claims: [...]`, without naming the owner. There,
restart the server to clear the stale claim, or re-register the worker with a different `--worker-ip`.

## Kubernetes Cluster Settings Cannot Be Saved

Editing any field of a `Kubernetes` cluster fails with:

```text
The first k8s_options.volumeMounts entry is reserved for the tokenflash data dir (/var/lib/tokenflash) and is required. Send back the entry the cluster already carries, or omit k8s_options entirely to leave the stored options unchanged.
```

The first `volumeMounts` entry of a Kubernetes cluster is the reserved tokenflash data dir, and every
submitted `k8s_options` has to carry it — see
[Volume Mounts](user-guide/cluster-management.md#kubernetes-cluster-options). This cluster has no
such entry stored, so there is nothing to send back: `GET /v2/clusters/<id>` either leaves
`k8s_options` out of the response or returns it without `volumeMounts`. The settings form attaches a
`k8s_options` object on every save, so every edit is refused; only a `PUT` that leaves `k8s_options`
out entirely is accepted.

It affects installs whose Default Cluster was created by the server itself as a Kubernetes cluster
(the Helm chart sets `TOKENFLASH_DEFAULT_CLUSTER_KUBERNETES=true`) before the release that seeds the
entry at bootstrap. The backfill that repairs older clusters runs before the Default Cluster is
created, so it never saw the row, and once stamped it never runs again — the empty options survive
upgrades. Serving is unaffected: worker manifests still render with the data dir, and chart-managed
workers take their volumes from the chart. Only saving settings is blocked.

Repair the stored row through the API. Read the cluster first: `PUT` replaces `k8s_options`
wholesale, so any other key it carries (`namespace`, `gpuInstanceOptions`, …) has to be merged into
the payload, and `name` must match the cluster's current name.

```bash
# Read the cluster.
curl -s http://<server>/v2/clusters/<id> \
  -H "Authorization: Bearer <YOUR_API_KEY>"

# Send it back with the reserved entry in the first slot.
curl -X PUT http://<server>/v2/clusters/<id> \
  -H "Authorization: Bearer <YOUR_API_KEY>" -H "Content-Type: application/json" \
  -d '{
    "name": "<current cluster name>",
    "k8s_options": {
      "volumeMounts": [{
        "name": "tokenflash-data-dir",
        "mountPath": "/var/lib/tokenflash",
        "readOnly": false,
        "volumeSource": {"hostPath": {"path": "/var/lib/tokenflash", "type": "DirectoryOrCreate"}}
      }]
    }
  }'
```

The validation rejects an *empty* `volumeMounts`; it does not require the entry to already exist in
storage, so this writes it. Afterwards `GET` returns the entry, the settings form's round trip
passes validation, and saving works again — no restart needed. Clusters created by a release that
seeds the entry are never in this state.
