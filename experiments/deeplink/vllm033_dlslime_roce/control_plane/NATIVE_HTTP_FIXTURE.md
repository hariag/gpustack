# Native Worker-assignment CPU-only HTTP probe

This test packages the existing synthetic native BW150 launch fixture (`inside.sh`, `probe.py`) with an additional CPU channel check. It does not add or modify a GPUStack API route. The temporary coordinator binds an ephemeral loopback port inside an offline container. It forwards the caller's normal Worker bearer to the existing `GET /v2/model-instances/{id}/native-bw150/v1/start` on every event, checks the returned role/instance/restart and immutable deployment and artifact, then advances the same request ledger. Use the pinned GPUStack fixture revision containing the native prepare/start workflow; do not use a production Server or Worker token.

The packaged probe already performs the following extension after the native HTTP fixture. Alternatively embed the call in your own isolated version of that fixture:

```python
from native_http_cpu import exercise
asyncio.run(assert_and_publish_model_path(first, 30500, ModelInstanceStateEnum.STARTING))
exercise(base, ids, w["token"], other["token"])
```

This deliberately reuses the native launch endpoint as a proof of authenticated role assignment only. It is **not** a production token introspection protocol: once engines are RUNNING the STARTING route is not the request lease, and a single Worker principal authorizes both assignments local to it. Do not expose the fixture API, store the Worker credential, route request operations through the launch endpoint, or treat it as per-process identity.

The data plane is a real CPU Unix socketpair transferring 65,536 bytes as 64 fixed-format deterministic records (not tokenizer/GPU counters). Validate sender and independently measured receiver bytes, SHA-256, early and duplicate Decode rejection, actual corruption before claim, denied anonymous/unassigned/wrong-restart requests, file-descriptor closure, both terminal acknowledgements, and a fresh retry on the same logical request. This does not test a production engine, tenant-visible gateway, DLSlime/RDMA, or end-to-end real token generation.

For a production increment, join immutable model-instance assignment and its current runtime generation to an existing authenticated Worker channel; create request authority on the Server for incoming admitted inference; retain the pair and a tombstone until both runtime processes quiesce. Dispatch stage/arm and receive byte/core counter acknowledgements in the same tracked Worker lifetime without public routes, SSH, or trusting caller supplied endpoints. Test on two separately authenticated Workers once the scheduler can legally create a cross-worker native pair. The current native BW150 seal is deliberately one Worker and separate role device allocations.

## Running the packaged probe

Copy `native_http_cpu.py`, `probe.py`, `inside.sh` and `session_ledger.py` into a new mode-0700 scratch directory, mounted as `/state`. Use a non-root, `--network none`, `--cap-drop ALL`, bounded CPU-only container with PostgreSQL 17 binaries and the GPUStack dependencies present. Mount the pinned app checkout as `/src:ro`, its dependency environment at `/qa/venv`, and the matching runner dependencies at `/runner:ro`; the fixture deliberately uses no actual model. Run `bash /state/inside.sh` under a bounded timeout. Never point the script at an existing PostgreSQL database. Its dedicated loopback ports, credentials, socket directory and app state are generated in this scratch environment. Destroy the container and scratch after retaining only non-sensitive result evidence.

Positive markers from the 227 CPU run on native HTTP fixture revision `08e64758`, and the exact repeat against candidate `7c434447`: `NATIVE_ASSIGNMENT_CPU_ONLY verified_bytes=65536 synthetic_records=64 sha256=920d78d2e3e14d967ef2638656932beb6a2c73dcf2af1505802b43c218c8ef07` and `NATIVE_ASSIGNMENT_DENY_UNASSIGNED_ANONYMOUS_STALE_CORRUPT_DUPLICATE_REAP_PASS`; result log SHA-256 `84ebf8944e099f93e8f89651a88ec66323a955ced2b294a89d9ae00be96e43c4`. The documented “stale” case supplies a wrong restart to the actual server and separately tries a receipt after termination; this does not test a real Worker restart. Deliberate cleanup stopped its private Server and PostgreSQL after the checks.

## Optional stock Worker subprocess

After the default probe's `exercise(base,ids,w["token"],other["token"])` line, add:

```python
from native_http_stock_worker import exercise_stock_worker
exercise_stock_worker(base, token, req, ids)
```

Copy the helper to `/state`. The stock Worker requires its normal vendored tool directory: use the candidate's expected official gguf-parser v0.31.1 linux-amd64 release asset and fastfetch 2.25.0.1. Do not change the source tree or install them on the host. Place verified binaries and the matching version metadata in a private writable copy of the package's third-party directory and mount it over that directory in the isolated container. In the reported run the v0.31.1 parser was independently checked against release SHA-256 `20d4d262911d79622a953f5ac2b65b1975a3dfe45240352a9b54f19c4a025203`. The matched fastfetch binary was extracted from the already reviewed fixture image. No network or Docker socket is available inside the probe.

On exact `7c434447` the stock GPUStack CLI process normally registered to the fixture Server, its authenticated local management probe succeeded, anonymous access and the stock Worker's access to the other Worker's two role assignments were refused, and its local health probe disappeared after shutdown. The CPU transfer controls also passed in the same run. Expected marker: `STOCK_CPU_WORKER_AUTHENTIC_LOCAL_API_AND_UNASSIGNED_NATIVE_DENIAL_PASS`; overall result SHA-256 `068907b4a6be137d37bbdb5c718abe55d874b396e39e29de9d50f11f31dfe88c`. This independent stock Worker is intentionally not the assigned BW150 Worker and does not launch a model or the data-transfer sidecar.
