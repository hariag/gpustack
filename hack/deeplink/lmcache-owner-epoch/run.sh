#!/bin/bash
set -euo pipefail
umask 077
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/out:/checked-wheel HOME=/tmp TMPDIR=/tmp HF_HOME=/tmp/hf HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1 TOKENIZERS_PARALLELISM=false OMP_NUM_THREADS=2 UCX_TLS=tcp,self,cuda_copy VLLM_NIXL_SIDE_CHANNEL_HOST=127.0.0.1
pids=()
printf "%s\n" "$$-0-initial" > /out/gate/owner.0.epoch
printf "%s\n" "$$-1-initial" > /out/gate/owner.1.epoch
cleanup(){ for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done; wait 2>/dev/null || true; }
trap cleanup EXIT
python3 - <<'PY'
import torch,importlib.metadata as m,socket
assert torch.cuda.device_count()==3 and {n for _,n in socket.if_nameindex()}=={'lo'}
assert m.version('vllm')=='0.33.0' and m.version('lmcache')=='0.5.8'
import nixl
print('PINNED_LMCACHE_NIXL_STACK_READY',torch.__version__,nixl.__file__)
PY
DOT_DAEMON_EPOCH="$(cat /out/gate/owner.0.epoch)" lmcache server --l1-size-gb 1 --eviction-policy LRU --max-workers 4 --port 16755 --http-port 16757 >/out/lmcache-0.log 2>&1 & pids+=($!)
for i in $(seq 1 36); do
 if python3 -c "import socket;socket.create_connection(('127.0.0.1',16755),.4).close()" 2>/dev/null; then break; fi
 if ((i==36));then tail -n 38 /out/lmcache.log; exit 3; fi
 sleep 1
done
DOT_DAEMON_EPOCH="$(cat /out/gate/owner.1.epoch)" lmcache server --l1-size-gb 1 --eviction-policy LRU --max-workers 4 --port 16765 --http-port 16767 >/out/lmcache-1.log 2>&1 & pids+=($!)
for j in $(seq 1 36); do
 if python3 -c "import socket;socket.create_connection(('127.0.0.1',16765),.4).close()" 2>/dev/null; then break; fi
 if ((j==36));then tail -n 38 /out/lmcache-1.log; exit 3; fi
 sleep 1
done
common=(/models/qwen --served-model-name dot-combined --host 127.0.0.1 --dtype float16 --block-size 16 --tensor-parallel-size 1 --max-model-len 2048 --max-num-seqs 2 --gpu-memory-utilization .32 --enforce-eager --attention-backend TRITON_ATTN --disable-hybrid-kv-cache-manager --no-enable-prefix-caching)
P_CFG='{"kv_connector":"MultiConnector","kv_role":"kv_both","kv_load_failure_policy":"fail","kv_connector_extra_config":{"connectors":[{"kv_connector":"LeaseProbeConnector","kv_connector_module_path":"dot_lease_probe","kv_role":"kv_both","kv_connector_extra_config":{"lmcache.mp.port":16755}},{"kv_connector":"NixlConnector","kv_role":"kv_producer","kv_buffer_device":"cpu","kv_connector_extra_config":{"backends":["UCX"]}}]}}'
D_CFG='{"kv_connector":"NixlConnector","kv_role":"kv_consumer","kv_load_failure_policy":"fail","kv_buffer_device":"cpu","kv_connector_extra_config":{"backends":["UCX"]}}'
DOT_LEASE_OWNER=0 CUDA_VISIBLE_DEVICES=0 VLLM_NIXL_SIDE_CHANNEL_PORT=16856 XDG_CACHE_HOME=/tmp/cp VLLM_CACHE_ROOT=/tmp/vp python3 /out/lease_entry.py serve "${common[@]}" --port 16756 --kv-transfer-config "$P_CFG" >/out/prefill.log 2>&1 & pids+=($!)
CUDA_VISIBLE_DEVICES=2 VLLM_NIXL_SIDE_CHANNEL_PORT=16858 XDG_CACHE_HOME=/tmp/cd VLLM_CACHE_ROOT=/tmp/vd vllm serve "${common[@]}" --port 16758 --kv-transfer-config "$D_CFG" >/out/decode.log 2>&1 & pids+=($!)
P2_CFG="${P_CFG/16755/16765}"
DOT_LEASE_OWNER=1 CUDA_VISIBLE_DEVICES=1 VLLM_NIXL_SIDE_CHANNEL_PORT=16866 XDG_CACHE_HOME=/tmp/cq VLLM_CACHE_ROOT=/tmp/vq python3 /out/lease_entry.py serve "${common[@]}" --port 16766 --kv-transfer-config "$P2_CFG" >/out/prefill2.log 2>&1 & pids+=($!)
for port in 16756 16766 16758; do
 for i in $(seq 1 85); do
 if python3 -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:$port/health',timeout=1)" 2>/dev/null; then break; fi
 if ((i==85));then tail -n 40 /out/prefill.log /out/decode.log; exit 4; fi
 sleep 2
 done
done
export LMCACHE0_PID="${pids[0]}"
python3 /out/check.py
