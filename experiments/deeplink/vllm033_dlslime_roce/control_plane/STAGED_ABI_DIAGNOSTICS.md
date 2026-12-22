# Scoped PermissionError diagnostics for the staged ABI probe

For the retired first staged BW150 child, the unmodified `bb7f9e0` ABI probe returned exit 2 with `PermissionError` even when the reviewed no-device run used a read-only root, UID 1000, and private tmpfs-backed HOME/temp/cache paths. A subsequent live trace did identify the denial: in child `0026005d…`, EUID/GID 1000 could not traverse image directory `/gpustack` (root:root `0700`), so `verify_files()` failed at `Path.is_dir()` for the stage connector root (errno 13). The existing role program, engine METADATA and private tmpfs were readable/available. Trace log SHA-256: `7c7d2da5a6792613a788dd918d636174767d4c5fd9b788125767b7c5c5bf12e2`. This is not a GPU or version failure.

The optional `diagnose_staged_abi.py` is an **independent read-only wrapper**. It runs only the exact audited probe bytes (SHA-256 `081dd98641b10af437617b1360620c933b4c6d65c579379cfedd1e1b8edc8ee1`) and forwards the original parameters unchanged. It preserves the original probe's gate and exit status. Only if PermissionError reaches the audited ABI `main` (or the wrapper cannot read that exact probe file) is a diagnostic written. It prints safe labels, errno, the last function categories, and owner/group, mode, read and directory-search visibility of fixed reviewed paths. It does not print the exception text, arbitrary absolute paths, environment, or the contents of files.

After the coordinated normal Worker trial and only within the already-owned private runtime, keep the same exact image, UID/GID, read-only mounts/root, no-network/no-device plain runtime, approved library environment and private writable tmpfs. Mount this wrapper alongside the original audit code. Replace the Python script argument only:

```text
/audit/diagnose_staged_abi.py --probe /audit/worker_role_abi.py -- <original probe arguments>
```

The `staged-abi-permission` JSON is a triage record, not an ABI pass.
- For access to an exclusive audit/connector input, check the reported directory traversal and file read rights for the exact approved UID. Rebuild only the private audit staging tree if warranted; do not change the host or shared image permissions.
- For a denied use of the read-only root by a cache, redirect only the confirmed cache to the existing private writable tmpfs, not the whole root. Do not infer a cache problem from the word PermissionError.
- For engine/package/device visibility, do not bypass the probe, mount devices, raise container privileges, or use a different UID to get a passing result.

Local verification: three unit tests cover retained exit, path redaction and refusal to execute changed probe bytes. A separate genuine OS EACCES control in an unprivileged local process correctly reported only the `audited-probe` category, known file mode `0400`/read false and exit 2; result log SHA-256 `b5426105e9c05feeed3323885e297f46cc3a386d7491e352a6816403103e2d55`. Those tests verify the diagnostic, not the actual BW150 denial.

## Correction and acceptance gate

Use the previously reviewed traversable `/opt/deeplink` ancestor, without changing any of its or `/gpustack`'s permissions. Only the private staged role opts into these new targets:

- connectors: `/opt/deeplink/staged-plugin`, read-only;
- role-specific stage mount: `/opt/deeplink/staged-kv`, producer writable, consumer read-only;
- role config: `/opt/deeplink/staged-role.json`, mode 0444;
- staged preflight and existing manifest checker copied as immutable files `/opt/deeplink/staged-bw150-preflight.py` and `/opt/deeplink/deeplink_bw150_manifest.py`, exactly the existing native checker bytes/modes. The stock native planner and stock role remain unchanged.

The revised role program `sha256:f8e32b2e989ec663481eab5d0b1bd80a5b918eb9714d9751232f9fd967a71a34` refuses the old stage path. Use the existing reviewed base as the selected parent again; do not stack this layer on the rejected old child. The scoped Dockerfile still adds only its single role-program COPY and no chmod/RUN. Do not rerun the child `0026005d…` or its exception against the new path. First capture the new local immutable OCI config, DiffID and proof from the isolated build; only then establish a new exact allow-list entry and perform a real no-device ABI probe on that actual candidate.

The controlled 227 role fixture was rerun against stock native `7c434447` in an offline plain-runc container with an actual no-GPU/RDMA assertion (no current model or device allocations). 6/6 passed in 11.71 s, including exact relocated paths, preflight bytes and modes, original stock planner unchanged, and refusal of the old config. The CPU substitute/sidecar tests did not run a GPU model. Result log SHA-256 `96dddf50b643e7bb405e1799e40efe857036c2a41efb7ccb97e3e501237838fe`.

The relocated child `995e35fa…` has since passed both real identity readback and no-device ABI on BW150. See [STAGED_ROLE_DTK.md](STAGED_ROLE_DTK.md) for exact independent evidence and the current command. The diagnostic wrapper on the current branch pins the new exact ABI script; use the historical commit for the rejected first child's trace reproduction.
