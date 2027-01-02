#!/command/with-contenv /bin/bash
# shellcheck disable=SC1008,SC1090,SC1091
# ================================
# TokenFlash migration oneshot service
# ================================

SCRIPT_ROOT=/etc/s6-overlay/scripts
source "$SCRIPT_ROOT/base.sh"
# The config should be ready before starting
source "$TOKENFLASH_POSTGRES_CONFIG" || exit 1
source "$SCRIPT_ROOT/default-variables.sh"


migration_requested="${TOKENFLASH_DATA_MIGRATION:-false}"
if [ "${migration_requested,,}" = "true" ] || [ -n "${TOKENFLASH_MIGRATION_DATA_DIR:-}" ]; then
    if [ -f "$STATE_MIGRATION_DONE_FILE" ]; then
        echo "[INFO] Migration already completed previously. Skipping."
        exit 0
    fi

    echo "[INFO] Using the configured data directory for migration: ${DATA_DIR}."
    if tokenflash migrate --migration-data-dir "${DATA_DIR}" \
        --database-url "postgresql://root@localhost:${EMBEDDED_DATABASE_PORT}/tokenflash"; then
        if ! createDir "$(dirname -- "$STATE_MIGRATION_DONE_FILE")" || ! touch "$STATE_MIGRATION_DONE_FILE"; then
            echo "[ERROR] Import completed but the completion marker could not be saved."
            exit 1
        fi
        echo "[INFO] Migration completed successfully."
    else
        echo "[ERROR] Migration failed."
        exit 1
    fi
else
    echo "[INFO] No migration data dir specified, skipping."
fi
