#!/usr/bin/env bash
# Provision a co-located worker, control plane and telemetry services on Linux.
set -o errexit -o nounset -o pipefail
umask 077
here=$(cd -- "$(dirname -- "$0")" && pwd)
src=$(realpath "$here/../../../docker-compose/grafana/grafana_dashboards")
base="${TF_MONITORING_DIR:-$HOME/tokenflash-monitoring}"
img="${TF_SERVER_IMAGE:?set TF_SERVER_IMAGE to the released server image}"
: "${TF_CLUSTER_ID:?set TF_CLUSTER_ID}" "${TF_WORKER_ID:?set TF_WORKER_ID}" "${TF_WORKER_IP:?set TF_WORKER_IP}" "${TF_WORKER_NAME:?set TF_WORKER_NAME}"
test -s "$src/tokenflash-worker.json"
mkdir -p "$base"
cd "$base"
mkdir -p conf prometheus-data
python3 - "$here" <<'PY'
import ipaddress, json, os, pathlib, re, sys
source = pathlib.Path(sys.argv[1])
labels = {k: os.environ['TF_'+k.upper()] for k in ('cluster_id','worker_id','worker_name')}
assert int(labels['cluster_id']) > 0 and int(labels['worker_id']) > 0
ip = ipaddress.IPv4Address(os.environ['TF_WORKER_IP'])
if ip.is_unspecified or ip.is_loopback or ip.is_multicast:
    raise ValueError('Supply the actual non-loopback worker IPv4 address')
for name, data in {
    "prometheus.yml": (source/'prometheus.yml.in').read_text().replace('@WORKER_IP@', re.escape(str(ip))),
    "host.rules.yml": (source/'host.rules.yml').read_text(),
    "hosts.json": json.dumps([dict(labels=labels,targets=["127.0.0.1:32691"])]),
}.items():
    dst=pathlib.Path('conf')/name
    if dst.exists() and dst.read_text().strip()!=data.strip():
        raise SystemExit(f'Review existing configuration before replacing {dst}')
    if not dst.exists():
        dst.write_text(data)
PY
docker run --rm --network none --user "$(id -u):$(id -g)" -v "$PWD/conf:/etc/tokenflash:ro" --entrypoint /bin/promtool quay.io/prometheus/prometheus:v3.5.1 check config /etc/tokenflash/prometheus.yml
if ! docker container inspect tokenflash-host-metrics >/dev/null 2>&1; then
  docker run -d --name tokenflash-host-metrics --network host --pid host --restart unless-stopped --read-only --cap-drop=ALL --security-opt no-new-privileges:true --memory 160m --cpus=0.6 --log-opt max-size=8m --log-opt max-file=2 -v /:/host:ro,rslave quay.io/prometheus/node-exporter@sha256:d00a542e409ee618a4edc67da14dd48c5da66726bbd5537ab2af9c1dfc442c8a --web.listen-address=127.0.0.1:32691 --path.rootfs=/host --collector.disable-defaults --collector.cpu --collector.cpu.info --collector.meminfo --collector.loadavg --collector.diskstats --collector.filesystem --collector.netclass --collector.netdev --collector.stat --collector.time --collector.uname --collector.pressure --collector.vmstat --collector.netdev.device-exclude='^(lo|veth.*|docker.*|br-.*)$' --collector.netclass.ignored-devices='^(lo|veth.*|docker.*|br-.*)$' --collector.filesystem.mount-points-exclude='^/(dev|proc|sys|run|snap|var/lib/docker|var/lib/containers|var/lib/kubelet)(/|$)'
fi
if ! docker container inspect tokenflash-prometheus >/dev/null 2>&1; then
  docker run -d --name tokenflash-prometheus --network host --user "$(id -u):$(id -g)" --cap-drop=ALL --security-opt no-new-privileges:true --restart unless-stopped --memory=2g --cpus=2 --log-opt max-size=10m --log-opt max-file=2 -v "$PWD/conf:/etc/tokenflash:ro" -v "$PWD/prometheus-data:/prometheus" quay.io/prometheus/prometheus:v3.5.1 --config.file=/etc/tokenflash/prometheus.yml --storage.tsdb.path=/prometheus --storage.tsdb.retention.time=30d --storage.tsdb.retention.size=8GB --web.listen-address=127.0.0.1:32688
fi
mkdir -p grafana-data tempo-data grafana-config/{provisioning/{datasources,dashboards},dashboards}
touch grafana-config/password
test -s grafana.secret || openssl rand -hex 34 >grafana.secret
cat >grafana-config/grafana.ini <<'EOF'
[server]
http_addr = 127.0.0.1
http_port = 32687
root_url = %(protocol)s://%(domain)s:%(http_port)s/grafana/
serve_from_sub_path = false
[security]
admin_password = $__file{/etc/tokenflash/password}
allow_embedding = true
disable_gravatar = true
[auth.anonymous]
enabled = true
org_role = Viewer
[auth]
disable_login_form = true
[auth.basic]
enabled = false
[users]
allow_sign_up = false
[analytics]
reporting_enabled = false
check_for_updates = false
check_for_plugin_updates = false
[plugins]
preinstall_disabled = true
[log]
mode = console
EOF
cat >grafana-config/provisioning/datasources/tokenflash.yaml <<'EOF'
apiVersion: 1
datasources:
  - name: Prometheus
    type: prometheus
    uid: prometheus
    url: http://127.0.0.1:32688
    isDefault: true
    access: proxy
    editable: false
    jsonData:
      timeInterval: 5s
  - name: Tempo
    type: tempo
    uid: tempo
    url: http://127.0.0.1:32683
    access: proxy
    editable: false
EOF
cat >grafana-config/provisioning/dashboards/tokenflash.yaml <<'EOF'
apiVersion: 1
providers:
  - name: TokenFlash
    orgId: 1
    type: file
    disableDeletion: true
    allowUiUpdates: false
    updateIntervalSeconds: 30
    options:
      path: /etc/tokenflash/dashboards
EOF
python3 - "$src" <<'PY'
import sys, json, pathlib
for path in pathlib.Path(sys.argv[1]).glob('tokenflash-*.json'):
    d = json.loads(path.read_text())
    def rename(row):
        for key in ('title','description','name'):
            if key in row and isinstance(row[key],str):
                row[key] = row[key].replace('TokenFlash','TokenFlash')
        for item in row.get('panels',[]):rename(item)
    rename(d)
    pathlib.Path('grafana-config/dashboards',path.name).write_text(json.dumps(d,ensure_ascii=False))
PY
cat >conf/tempo.yaml <<'EOF'
auth_enabled: false
server:
  http_listen_address: 127.0.0.1
  http_listen_port: 32683
  grpc_listen_address: 127.0.0.1
  grpc_listen_port: 32686
  log_level: warn
distributor:
  receivers:
    otlp:
      protocols:
        grpc:
          endpoint: 127.0.0.1:32684
        http:
          endpoint: 127.0.0.1:32685
ingester:
  max_block_duration: 5m
compactor:
  compaction:
    block_retention: 168h
storage:
  trace:
    backend: local
    wal:
      path: /var/lib/tempo/wal
    local:
      path: /var/lib/tempo/blocks
    block:
      version: vParquet4
memberlist:
  bind_addr: ["127.0.0.1"]
  bind_port: 32692
  advertise_addr: 127.0.0.1
usage_report:
  reporting_enabled: false
EOF
args=(--network host --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt=no-new-privileges --restart unless-stopped --log-opt max-size=12m --log-opt max-file=2 --memory=1g --cpus=1.5)
if ! docker container inspect tokenflash-tempo >/dev/null 2>&1; then
docker run -d --name tokenflash-tempo "${args[@]}" -v "$PWD/tempo-data:/var/lib/tempo" -v "$PWD/conf/tempo.yaml:/etc/tokenflash/tempo.yaml:ro" --entrypoint /usr/local/bin/tempo "$img" -config.file=/etc/tokenflash/tempo.yaml
fi
if ! docker container inspect tokenflash-grafana >/dev/null 2>&1;then
docker run -d --name tokenflash-grafana "${args[@]}" -v "$PWD/grafana-data:/var/lib/grafana" -v "$PWD/grafana-config:/etc/tokenflash:ro" -v "$PWD/grafana.secret:/etc/tokenflash/password:ro" -e GF_PATHS_PROVISIONING=/etc/tokenflash/provisioning -e GF_PATHS_DATA=/var/lib/grafana -e GF_PATHS_PLUGINS=/var/lib/grafana/plugins -e GF_PATHS_LOGS=/var/lib/grafana/log -e GF_SERVER_HTTP_PORT=32687 -e GF_SERVER_HTTP_ADDR=127.0.0.1 -e GF_SERVER_ROOT_URL='%(protocol)s://%(domain)s:%(http_port)s/grafana/' -e GF_SERVER_SERVE_FROM_SUB_PATH=false -e GF_AUTH_ANONYMOUS_ENABLED=true -e GF_AUTH_ANONYMOUS_ORG_ROLE=Viewer --entrypoint /usr/local/bin/grafana-server "$img" --homepath /opt/grafana --config /etc/tokenflash/grafana.ini
fi
