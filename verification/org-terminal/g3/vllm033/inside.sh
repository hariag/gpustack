#!/usr/bin/env bash
#!/usr/bin/env bash
set -euo pipefail
export HOME=/state/hf HOME_CACHE=/state/cache HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1
export HF_HOME=/state/hf XDG_CACHE_HOME=/state/cache OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false
mkdir -p "$HOME" "$HOME_CACHE"
python3 -c 'import importlib.metadata as m; assert m.version("vllm")=="0.33.0"; print("VLLM_PACKAGE",m.version("vllm"),flush=True)'
if test "$VMODE" = render; then
  export CUDA_VISIBLE_DEVICES=""
  set -- launch render /model
else
  set -- serve /model --enable-scale-out --dtype bfloat16 --max-model-len 512 --max-num-seqs 2 --enforce-eager
  if test "$VMODE" = gpu; then set -- "$@" --gpu-memory-utilization 0.22; fi
  if test "$VMODE" = cpu; then export VLLM_CPU_KVCACHE_SPACE=2; fi
fi
vllm "$@" --host 127.0.0.1 --port 55662 --served-model-name workspace-native-033 > /state/server.log 2>&1 &
engine=$!
trap 'kill "$engine" 2>/dev/null || true; wait "$engine" || true' EXIT
export VNATIVE_PID="$engine"
python3 /job/probe.py || { tail -40 /state/server.log; exit 1; }
