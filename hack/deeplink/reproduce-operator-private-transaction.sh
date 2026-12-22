#!/usr/bin/env bash
# Run on an explicitly approved Docker Linux validation host. No model/GPU.
set -euo pipefail
umask 077
test "$(df -Pm / | awk 'NR==2{print $4}')" -gt 4900
image="${1:?read-only already approved local anchor image ID}"
d=$(mktemp -d /tmp/dot-deeplink-private-net.XXXXXXXX)
case "$d" in /tmp/dot-deeplink-private-net.*) ;; *) exit 9;; esac
anchor=""
stop_owned() {
  local file="$1" expect="$2" pid
  [ -s "$file" ] || return 0
  pid=$(cat "$file")
  [[ "$pid" =~ ^[1-9][0-9]*$ ]] || return 1
  sudo -n kill -0 "$pid" 2>/dev/null || return 0
  sudo -n cat "/proc/$pid/cmdline" | tr '\0' '\n' | grep -Fxq -- "$expect" || return 1
  sudo -n kill -TERM "$pid"
  for _ in $(seq 1 15); do
    sudo -n kill -0 "$pid" 2>/dev/null || return 0
    grep -q '^State:[[:space:]]*Z' "/proc/$pid/status" 2>/dev/null && return 0
    sleep 1
  done
  return 1
}
cleanup() {
  local rc=$?
  trap - EXIT
  if ! stop_owned "$d/daemon.pid" "$d/config.json"; then
    echo "private Docker cleanup pending" >&2; exit 1
  fi
  if ! stop_owned "$d/containerd.pid" "$d/containerd.sock"; then
    echo "private containerd cleanup pending" >&2; exit 1
  fi
  if [ -n "$anchor" ]; then sudo -n docker rm -fv "$anchor" >/dev/null; fi
  sudo -n rm -rf -- "$d"
  echo EXACT_PRIVATE_DOCKER_CONTAINERD_ANCHOR_RECLAIMED
  exit "$rc"
}
trap cleanup EXIT
tar -C "$d" -xf -
anchor=$(sudo -n docker run -d --pull never --runtime runc --network none \
  --read-only --cap-drop ALL --security-opt no-new-privileges --user 1000:1000 \
  --cpus 2 --pids-limit 128 --entrypoint sleep "$image" 240)
sudo -n docker exec "$anchor" /bin/sh -ec 'test ! -e /dev/nvidiactl && test ! -e /dev/dri && test ! -e /dev/infiniband && test ! -e /var/run/docker.sock'
ap=$(sudo -n docker inspect --format '{{.State.Pid}}' "$anchor")
test -z "$(sudo -n nsenter -t "$ap" -n ip route show default)"
sudo -n sh -c 'nohup timeout --signal=TERM 155 nsenter -t "$1" -n /bin/sh -c '"'"'echo $$ > "$1/containerd.pid"; exec /usr/bin/containerd --address "$1/containerd.sock" --root "$1/cd-root" --state "$1/cd-state"'"'"' -- "$2" >"$2/containerd.log" 2>&1 </dev/null &' -- "$ap" "$d"
for _ in $(seq 1 20); do [ -S "$d/containerd.sock" ] && break; sleep 1; done
test -S "$d/containerd.sock"
python3 - "$d" <<'PY'
import grp,json,os,sys
d=sys.argv[1]
cfg = {
    "hosts": ["unix://"+d+"/docker.sock"], "data-root": d+"/data",
    "exec-root": d+"/runtime", "pidfile": d+"/daemon.pid",
    "containerd": d+"/containerd.sock", "bridge": "none",
    "iptables": False, "ip6tables": False, "ip-forward": False, "ip-masq": False,
    "storage-driver": "vfs", "group": grp.getgrgid(os.getgid()).gr_name,
}
with open(d+"/config.json", "w") as handle:
    json.dump(cfg, handle)
PY
sudo -n sh -c 'nohup timeout --signal=TERM 130 nsenter -t "$1" -n /usr/bin/dockerd --config-file "$2" >"$3" 2>&1 </dev/null &' -- "$ap" "$d/config.json" "$d/daemon.log"
for _ in $(seq 1 20); do [ -S "$d/docker.sock" ] && docker -H "unix://$d/docker.sock" info >/dev/null 2>&1 && break; sleep 1; done
test "$(docker -H "unix://$d/docker.sock" info --format '{{.DockerRootDir}}')" = "$d/data"
an=$(sudo -n readlink "/proc/$ap/ns/net")
test "$an" != "$(readlink /proc/self/ns/net)"
test "$an" = "$(sudo -n readlink "/proc/$(cat "$d/daemon.pid")/ns/net")"
test "$an" = "$(sudo -n readlink "/proc/$(cat "$d/containerd.pid")/ns/net")"
grep -Fq "$d/containerd.sock" "$d/daemon.log"
! grep -Fq 'unix:///run/containerd/containerd.sock' "$d/daemon.log"
fixture="sha256:723f5e668f1236dad0dddf33cafd94cf6761ae91d42885cc04213133fb41d6d9"
test "$(df -Pm / | awk 'NR==2{print $4}')" -gt 4900
test "$(sudo -n docker image inspect "$fixture" --format '{{.Id}}')" = "$fixture"
sudo -n docker image save "$fixture" | docker -H "unix://$d/docker.sock" image load >/dev/null
test "$(df -Pm / | awk 'NR==2{print $4}')" -gt 4400
test "$(docker -H "unix://$d/docker.sock" image inspect "$fixture" --format '{{.Id}}')" = "$fixture"
PYTHONPATH="$d" python3 -B "$d/hack/deeplink/probe-operator-private-transaction.py" "unix://$d/docker.sock" "$d/data" --fixture-image "$fixture"
test -z "$(sudo -n nsenter -t "$ap" -n ip route show default)"
