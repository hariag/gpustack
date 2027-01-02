# Troubleshooting

## View TokenFlash Logs

You can view TokenFlash logs with the following commands for the default setup:

```bash
docker logs -f tokenflash
```

## Enable Debug Mode

You can enable the `DEBUG` mode by setting the `--debug` flag when running TokenFlash:

```bash
export TOKENFLASH_DEBUG=true
# tokenflash start --debug
```

You can also enable TokenFlash's debug mode at runtime by running the following command inside the **server container**:

```bash
tokenflash reload-config --set debug=true
```

`--debug` enables verbose logging without starting Python memory allocation tracing. To enable memory profiling, set `TOKENFLASH_DEBUG_ENABLE_TRACEMALLOC=true` before starting TokenFlash. This setting defaults to `false`, works independently of `--debug`, and requires a restart. Enable it when investigating memory usage, since tracing adds CPU and memory overhead.

## Configure Log Level

The log level endpoints require authentication.

You can configure log level of the TokenFlash server at runtime by running the following command inside the **server container**. Authenticate with an admin API key:

Use the admin key supplied in `TOKENFLASH_API_KEY`. If the log level is managed in Settings, change it there. A temporary override returns HTTP 409 in that case.

```bash
curl -fsS -X PUT http://localhost/debug/log_level \
    -H "Authorization: Bearer ${TOKENFLASH_API_KEY:?}" \
    -d "debug"
```

The same applies to TokenFlash workers. Authenticate with the local worker token (defaults to `/var/lib/tokenflash/worker_token`):

```bash
curl -fsS -X PUT http://localhost:10150/debug/log_level \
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

If a worker detects no devices after [installation](./installation/requirements.md), run the command in that worker’s container.

```bash
TOKENFLASH_RUNTIME_LOG_LEVEL=debug TOKENFLASH_RUNTIME_LOG_EXCEPTION=1 tokenflash-runtime detect --format json
```

Before contacting [范特科技](https://www.fanttec.com/), remove secrets and private data from all diagnostic output.

## Assist in Model Deployment Diagnosis

In the worker container, set `MODEL_INSTANCE_NAME` to the name of the affected model instance, then inspect its status.

```bash
tokenflash-runtime inspect "$MODEL_INSTANCE_NAME"
```

Before contacting [范特科技](https://www.fanttec.com/), remove secrets and private data from all diagnostic output.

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

An older `Kubernetes` cluster may have no reserved volume recorded. The following error occurs when a client sends empty volume settings.

```text
The first k8s_options.volumeMounts entry is reserved for the tokenflash data dir (/var/lib/tokenflash) and is required. Send back the entry the cluster already carries, or omit k8s_options entirely to leave the stored options unchanged.
```

1. Open the cluster for editing. Under **Advanced → Volume Mounts**, expand `tokenflash-data-dir`. Keep the container path `/var/lib/tokenflash`.
2. Verify the actual data directory on every worker before entering the host path. Keep any custom path. If paths differ, resolve the difference before saving. Saving the form never moves data.
3. Save, reopen the cluster and compare its namespace, other volumes and device settings. Follow the registration instructions before replacing any worker.

API clients must include the reserved volume as the first `volumeMounts` entry when sending `k8s_options`. Read the cluster before updating. Preserve the other settings because `PUT` replaces the entire object. To leave the settings unchanged, omit that field. See [Volume mounts](user-guide/cluster-management.md#kubernetes-cluster-options).
