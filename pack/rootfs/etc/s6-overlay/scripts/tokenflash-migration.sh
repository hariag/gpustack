#!/command/with-contenv /bin/bash
# shellcheck disable=SC1008,SC1090,SC1091
# ================================
# TokenFlash migration oneshot service
# ================================

SCRIPT_ROOT=/etc/s6-overlay/scripts
source "$SCRIPT_ROOT/base.sh"
# The config should be ready before starting
source "$TOKENFLASH_POSTGRES_CONFIG"
source "$SCRIPT_ROOT/default-variables.sh"


if [ "${TOKENFLASH_DATA_MIGRATION}" = "true" ]; then
    if [ -f "$STATE_MIGRATION_DONE_FILE" ]; then
        echo "[INFO] Migration already completed previously. Skipping."
        exit 0
    fi

    echo "[INFO] Using TOKENFLASH_MIGRATION_DATA_DIR: ${DATA_DIR}."
    if tokenflash migrate --migration-data-dir "${DATA_DIR}" \
        --database-url "postgresql://root@localhost:${EMBEDDED_DATABASE_PORT}/tokenflash"; then
        # shellcheck disable=SC2086
        createDir "$(dirname ${STATE_MIGRATION_DONE_FILE})"
        touch "$STATE_MIGRATION_DONE_FILE"
        echo "[INFO] Migration completed successfully."
    else
        echo "[ERROR] Migration failed."
        exit 1
    fi
else
    echo "[INFO] No migration data dir specified, skipping."
fi
