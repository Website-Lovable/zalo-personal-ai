#!/bin/sh
# Runs inside the postgres:16-alpine backup container.
# Env vars (all set by docker-compose):
#   PGHOST, PGUSER, PGPASSWORD, PGDATABASE  — connection
#   BACKUP_INTERVAL_HOURS  — hours between backups (default 24)
#   BACKUP_KEEP            — number of .sql.gz files to keep (default 14)

set -e

INTERVAL_HOURS=${BACKUP_INTERVAL_HOURS:-24}
KEEP=${BACKUP_KEEP:-14}
BACKUP_DIR=/backups

mkdir -p "$BACKUP_DIR"

echo "[backup] starting — interval=${INTERVAL_HOURS}h keep=${KEEP}"

while true; do
    TIMESTAMP=$(date -u +"%Y%m%d_%H%M%S")
    FILE="$BACKUP_DIR/zalo_ai_${TIMESTAMP}.sql.gz"

    echo "[backup] $(date -u) — dumping to $FILE"
    if pg_dump --no-password | gzip > "$FILE"; then
        echo "[backup] done: $FILE ($(du -sh "$FILE" | cut -f1))"
    else
        echo "[backup] ERROR: pg_dump failed, skipping prune"
        sleep 60
        continue
    fi

    # Keep only the newest $KEEP files, delete the rest
    ls -t "$BACKUP_DIR"/zalo_ai_*.sql.gz 2>/dev/null \
        | tail -n +$((KEEP + 1)) \
        | while IFS= read -r old; do
            echo "[backup] pruning $old"
            rm -f "$old"
        done

    echo "[backup] sleeping ${INTERVAL_HOURS}h"
    sleep $((INTERVAL_HOURS * 3600))
done
