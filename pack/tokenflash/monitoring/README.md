# TokenFlash host monitoring

The CPU, Network and Storage views consume real host telemetry. An existing Prometheus deployment can use the rules and scrape jobs here without running a second stack.

## Co-located installation

Use a Linux Docker host where this server and worker share the host network. Use an unprivileged Docker operator account. The script needs Bash, OpenSSL, Python 3, Docker and a release image containing the Grafana and Tempo binaries. The worker must advertise its routable private IPv4 address. Keep the two metrics listeners bound to loopback.

1. Export TF_SERVER_IMAGE, TF_CLUSTER_ID, TF_WORKER_ID, TF_WORKER_NAME and TF_WORKER_IP with values from the installed worker. Optionally set TF_MONITORING_DIR to a private persistent directory on a local disk.
2. From the repository root run `bash pack/tokenflash/monitoring/start.sh`. The script validates the scrape configuration and refuses to replace conflicting target definitions. It provisions the official node exporter and Prometheus, Grafana and Tempo, using host networking and loopback listeners. An existing container with the configured name is left alone.
3. Configure the server with metrics on 127.0.0.1 port 32689, `--prometheus-url http://127.0.0.1:32688 --grafana-url http://127.0.0.1:32687 --trace-otlp-endpoint 127.0.0.1:32684 --trace-query-url http://127.0.0.1:32683`. Enable external monitoring integration. Use port 32682 for worker metrics, 32684 for OTLP gRPC. Keep the dashboard proxy inside the authenticated platform. The loopback Grafana instance grants Viewer access, so never publish it directly.
4. Verify Prometheus targets and rules at `/api/v1/targets` and `/api/v1/rules` on port 32688, Grafana health at `/api/health` on 32687 and Tempo readiness at `/ready` on 32683. Allow one minute for rates and two minutes above a limit for utilization alerts. Open each host view and a worker monitoring dashboard as a permitted user.

## Existing or multi-worker stack

Provide one node exporter per worker. Replace the single-host discovery mapping with your private service discovery and add each worker to the node job using exactly its numeric worker_id and cluster_id. Use a private scrape network with access controls. Duplicate live targets for a worker are rejected. Keep the node collector focused on physical interfaces, block devices, mounts, load, CPU and memory. Map partitioned storage by major and minor numbers. Where a block device does not export separate I/O counters its rates stay unavailable.

Install host.rules.yml and scrape /metrics/host-thresholds on the server metrics listener as the tokenflash-thresholds job. Set the node job name to tokenflash-node. Worker-scoped alert settings use the existing system settings table. Only numeric thresholds and resource IDs are exported. Initial limits are 85% CPU, 80% link usage and 85% filesystem usage. Thresholds, discovery and dashboard bindings must refer to the same platform instance. These alerts are visible in the console. No external receiver or notification credentials are provisioned.

The examples keep metrics for up to 30 days or 8 GB, whichever comes first, and local traces for 7 days. Keep credentials and runtime data outside Git. Stop only the four monitoring containers to disable this stack, retaining the state directory for rollback.
