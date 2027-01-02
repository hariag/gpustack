# Migrating from v0.7 and Earlier Versions to v2

!!! note

    This page covers releases up to v0.7. If you already use PostgreSQL on `rc1`, follow `pack/UPGRADE.md` in the release source. Restore your backup into an isolated database and inject its `TOKENFLASH_DATABASE_URL`. Set `SOURCE_NAMESPACE` to the previous product prefix in lowercase and run the read-only inventory below. Exit code 1 with a JSON report means matches remain. Investigate any error before continuing.

```bash
python -m tokenflash.cmd.namespace --source "$SOURCE_NAMESPACE" --check
```

For Kubernetes, verify `tokenflash-data-dir` and the container path `/var/lib/tokenflash`. Check each node’s actual host mount. Copy and verify data from the previous default directory before passing `--k8s-data-ready` to the namespace migration. This flag does not copy data. Keep custom host paths intact.

## Before Migration

### Breaking Changes

#### 1. Removal of Ollama Model Source (since v0.7.x)

- **Change:** Starting from version 0.7, TokenFlash no longer supports `ollama` as a model source.
- **Impact:** Models, Model Files, and Model Instances whose source is `ollama` will not be preserved during the upgrade process.
- **Action Required:**  If you are upgrading from a version earlier than v0.7 and currently have models deployed from the `ollama` source, you must migrate these models manually before upgrading.  
  We recommend re-deploying affected models using one of the supported sources:
    - Hugging Face
    - ModelScope
    - Local path

    You can perform this migration by re-deploying the models through the **TokenFlash UI** before initiating the upgrade.

### Backup Your Data

Stop writes and back up the database, data volumes, configuration and model files. Test a restore before upgrading. Keep the original database, images and volumes together for rollback. Check the [installation requirements](./installation/requirements.md) and verify that Docker and the accelerator runtime are available on the appropriate hosts.

## Migration Steps

### Identify Your Legacy Data Directory

Inspect the mounted volume and previous startup configuration. See [data locations](faq.md#where-are-tokenflashs-data-stored). Set `MIGRATION_COPY` to the absolute host path of a writable disposable copy. Grant the required service accounts access to that copy only. Do not broaden permissions on parent directories.

### Migrate Server Using Docker

Set `TOKENFLASH_IMAGE` to the local image reference you verified, including a fixed tag or digest. Use the same release on the server and workers.

#### Embedded Database Migration (SQLite → PostgreSQL)

Use this procedure only for an offline SQLite snapshot. Keep `database.db` and its WAL together. The following command starts an isolated server with a new PostgreSQL target. It requires a working copy with no previous PostgreSQL directories or completion marker.

```bash
(
  set -eu
  test -s "$MIGRATION_COPY/database.db"
  for path in postgresql/data postgres/data run/state_migration_done run/migration_done; do
    test ! -e "$MIGRATION_COPY/$path" || exit 1
  done
  docker run -d --name tokenflash-migration-preview --network none --pull=never \
    --mount "type=bind,src=$MIGRATION_COPY,dst=/var/lib/tokenflash" \
    --env TOKENFLASH_DATA_MIGRATION=true \
    "$TOKENFLASH_IMAGE" --disable-worker --gateway-mode disabled \
    --disable-builtin-observability
)
```

Inspect the container logs, verify `run/state_migration_done` in the copy and compare account, deployment and usage records. Remove `TOKENFLASH_DATA_MIGRATION` from subsequent starts. If the import failed, diagnose the error and repeat with a fresh copy. Never erase an existing database or marker to force a retry.

#### External Database Migration

Restore into a separate database. Pass its connection string through `TOKENFLASH_DATABASE_URL` and keep `TOKENFLASH_DATA_MIGRATION` unset. Allow the isolated server to reach only the test database. Verify the schema revision and row counts before scheduling a cutover.

### Migrate Workers Using Docker

Start with one Linux test worker. Generate the registration command for the target cluster in the upgraded console. Verify the server URL, registration credentials, volume mounts and runtime. Use a separate copy of the worker data. Confirm that the worker is online and can load a test model before moving the others.

### Other GPU Architectures

Check the [accelerator runtime requirements](./installation/requirements.md#accelerator-runtime-requirements) for each host. Use the device mappings and container runtime for the installed accelerator and driver.

### Recreating Model Instances

If an instance remains in `Starting`, check the worker logs, model path, image availability and available memory. Once the cause is resolved, recreate one affected instance and send a test request before proceeding.

### Migration from llama-box

If you were using llama-box as the inference backend in previous versions, please note that llama-box is no longer supported as of v2.0.0. Use llama.cpp via the custom inference backend instead.

1. Create a `llama.cpp` custom backend on Inference Backend page. For llama.cpp configuration, refer to this [document](./user-guide/inference-backend-management.md#enable-community-inference-backend).
2. Go to the Deployment page, modify the model originally launched with llama-box, change the backend to llama.cpp
3. Recreate the model instance after saving.

!!! Note

    Distributed inference across multiple workers is currently not supported with custom inference backends.

### Migration from Custom Backend Versions

If you were using a custom backend version in TokenFlash versions prior to v2.0.0, please note that those versions relied on Python virtual environments, which are **no longer supported** as of v2.0.0. All inference backends now run in containerized environments.

To continue using your models, you’ll need to **recreate them** using one of the following approaches:

**Option 1 - Use a Built-in Backend Version:**

TokenFlash v2.0.0+ provides multiple pre-configured versions of built-in inference backends. Recreate your model deployment and select the built-in backend version that best matches your model’s requirements.

**Option 2 - Add a Custom Version to a Built-in Backend:**

If none of the built-in versions meet your needs, you can extend a built-in inference backend by adding a custom version. For detailed instructions, refer to this guide: [Add a Custom Version to the Built-in vLLM Inference Backend](user-guide/inference-backend-management.md#example-add-a-custom-version-to-the-built-in-vllm-inference-backend).
