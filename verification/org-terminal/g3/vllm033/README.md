# vLLM 0.33.0 official render-to-generate acceptance

Independent engine evidence only. This test is not organization membership,
trusted remote TokenFlash Worker identity, durable user usage or billing proof.
There are no runtime switches, hooks, deployments or new production routes.

- Existing NVIDIA Dynamo vLLM runtime 1.7.1, installed vLLM 0.33.0, exact image
  ID `sha256:8306073109f81ffae91ef287f8e6718be613114d1fd0dcd3018bf2b71c7dfb6f`.
  Single isolated A10, Qwen3-0.6B BF16, network disabled, no published port.
- [Official renderer](https://docs.vllm.ai/en/v0.33.0/serving/online_serving/renderer/)
  emits the original chat's 20 prompt IDs. Both trials have exact canonical
  compact-JSON token-ID SHA256
  `b8883dce963de562c00926d607063b77876c5033b7bd9352a2aaf8a3bff6d7a2`.
- [Official token-in/token-out](https://docs.vllm.ai/en/v0.33.0/serving/online_serving/token_in_token_out/)
  consumes those exact IDs and returns the same prompt IDs and a linked request
  ID. Hard-cap 3 yields prompt 20 / output 3 / total 23 and IDs [16, 11, 220].
  Hard-cap 32 yields prompt 20 / output 32 / total 52. The ordinary coupled
  OpenAI chat endpoint matched the exact usage in both controls.
- Successful original run transcript SHA256
  `2c01c9b8e67bbe574a851a78be065870629fb0735f427862f5672d8b0c205044`,
  original server log SHA256
  `82153dd5dbc2c2a5c83466f89cb343fcda94b8f8eccde626d124a2c08e6e99cc`.
  Hardware was released after validation. These proofs are for the pinned
  runtime/flags only, not generic availability across GPUs/backends.

## Reproduce in a disposable authorized lab

Use the pinned runtime, known Qwen3-0.6B weights read-only at `/model`, a fresh
writable `/state`, an explicitly isolated GPU, and run the adjacent scripts in
a no-network container with no exposed port or production credentials.
Mount this fixture directory at `/job`, execute `VMODE=gpu bash /job/inside.sh`.
The script runs `vllm serve` with the documented `--enable-scale-out` flag and
waits for application readiness before exercising the official endpoints.
Use a bounded external container lifetime and restore or release any shared
reservation independently; never stop existing services from this fixture.
Do not treat the optional renderer-only mode as generation. A CUDA-only
runtime can fail device inference without a GPU; a supported CPU build is
separate.
