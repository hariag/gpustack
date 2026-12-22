#!/usr/bin/env bash
# Executed only inside the owner's existing plain-runc no-device probe.
set -euo pipefail
: "${1:?The outer inspected exact config ID is required}"
[[ "$1" == sha256:995e35fa45cec0a42d873d2e48acab1ef98eff4c03a67045a9813b4830f7fe77 ]]
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH=/opt/deeplink/staged-plugin
export VLLM_USE_V2_MODEL_RUNNER=0
export VLLM_USE_FLASHINFER_SAMPLER=0
/usr/local/bin/python3 /audit/observe_relocated_identity.py "$1"
exec /usr/local/bin/python3 /audit/diagnose_staged_abi.py --probe /audit/worker_role_abi.py -- \
  --plugin-dir /opt/deeplink/staged-plugin --plugin-pins /audit/staged-plugin-pins.json \
  --role-program-sha256 sha256:f8e32b2e989ec663481eab5d0b1bd80a5b918eb9714d9751232f9fd967a71a34 --bw150-staged-image-config "$1"
