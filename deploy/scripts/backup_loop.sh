#!/bin/sh
# Runs inside the postgres:16-alpine backup container.
# Env vars (all set by docker-compose):
#   PGHOST, PGUSER, PGPASSWORD, PGDATABASE  — connection
#   BACKUP_INTERVAL_HOURS    — hours between backups (default 24)
#   BACKUP_INTERVAL_MINUTES  — overrides the hours when set (two-machine mode: 10)
#   BACKUP_KEEP              — number of zalo_ai_*.sql.gz files to keep (default 14)
# Two-machine mode only (docs/VAN_HANH_2_MAY.md), all empty on one machine:
#   CLUSTER_NODE_NAME   — written into the file name: zalo_ai_<NODE>_<timestamp>.sql.gz
#   CLUSTER_STATUS_URL  — this machine's /cluster/status/; backups are taken only while it
#                         says this machine is the active one
#   CLUSTER_STATE_DIR   — folder shared with the cluster guard: restore-request ->
#                         restore-done / restore-failed
#
#   BACKUP_ROOT              — folder for the dumps inside the container (default /backups)
#   BACKUP_WAIT_SECONDS      — how long to wait for the database before giving up (default 120)
#
#   sh backup_loop.sh once   -> one backup now (used before switching back), then exit
#
# A dump only counts when pg_dump itself succeeded and the gzip file is complete: before
# 13/12/2026 `pg_dump | gzip` took gzip's exit code, so a restart while the database was still
# starting wrote a 20-byte empty file, called it done, and pruned a good older backup.

set -u

KEEP=${BACKUP_KEEP:-14}
BACKUP_DIR=${BACKUP_ROOT:-/backups}
WAIT=${BACKUP_WAIT_SECONDS:-120}
NODE=${CLUSTER_NODE_NAME:-}
STATUS_URL=${CLUSTER_STATUS_URL:-}
STATE_DIR=${CLUSTER_STATE_DIR:-/cluster}
if [ -n "${BACKUP_INTERVAL_MINUTES:-}" ]; then
    INTERVAL=$((BACKUP_INTERVAL_MINUTES * 60))
else
    INTERVAL=$(( ${BACKUP_INTERVAL_HOURS:-24} * 3600 ))
fi

mkdir -p "$BACKUP_DIR"

is_active() {
    [ -z "$STATUS_URL" ] && return 0
    wget -q -T 3 -O - "$STATUS_URL" 2>/dev/null | grep -q '"leader": true'
}

# Tell the app's health page (Sức khỏe hệ thống) about this backup. Best effort: an older
# database without the ops_systemheartbeat table just ignores it.
record_beat() {
    OK=$1; FILE=$2
    SIZE=$( [ -n "$FILE" ] && du -k "$BACKUP_DIR/$FILE" 2>/dev/null | cut -f1 || echo 0)
    psql --no-password -q -c "INSERT INTO ops_systemheartbeat (name, at, ok, detail) VALUES ('backup', now(), $OK, json_build_object('file', '$FILE', 'kb', '${SIZE:-0}', 'node', '${NODE:-single}', 'where', 'BACKUP_DIR')::jsonb) ON CONFLICT (name) DO UPDATE SET at = EXCLUDED.at, ok = EXCLUDED.ok, detail = EXCLUDED.detail;" >/dev/null 2>&1 || true
}

wait_for_db() {
    WAITED=0
    until pg_isready -q >/dev/null 2>&1; do
        [ "$WAITED" -ge "$WAIT" ] && return 1
        sleep 2
        WAITED=$((WAITED + 2))
    done
    return 0
}

# pg_dump into a gzip file; fails when pg_dump fails (its own exit code, not gzip's), when the
# gzip file is broken, or when the dump lacks PostgreSQL's end marker.
dump_to() {
    OUT=$1
    RC_FILE="$OUT.rc"
    { pg_dump --no-password; echo $? > "$RC_FILE"; } | gzip > "$OUT" || { rm -f "$RC_FILE"; return 1; }
    RC=$(cat "$RC_FILE" 2>/dev/null || echo 1)
    rm -f "$RC_FILE"
    [ "$RC" = "0" ] || return 1
    gzip -t "$OUT" 2>/dev/null || return 1
    gunzip -c "$OUT" | tail -n 5 | grep -q "PostgreSQL database dump complete" || return 1
    return 0
}

backup_now() {
    TIMESTAMP=$(date -u +"%Y%m%d_%H%M%S")
    if [ -n "$NODE" ]; then NAME="zalo_ai_${NODE}_${TIMESTAMP}"; else NAME="zalo_ai_${TIMESTAMP}"; fi
    # Write to a temp name first: the other machine must never pick up a half-written file.
    TMP="$BACKUP_DIR/.${NAME}.partial"
    echo "[backup] $(date -u) — dumping to $NAME.sql.gz"
    if ! wait_for_db; then
        echo "[backup] ERROR: database not ready after ${WAIT}s, no backup taken"
        record_beat false ""
        return 1
    fi
    if dump_to "$TMP"; then
        mv "$TMP" "$BACKUP_DIR/$NAME.sql.gz"
        echo "[backup] done: $NAME.sql.gz ($(du -sh "$BACKUP_DIR/$NAME.sql.gz" | cut -f1))"
        record_beat true "$NAME.sql.gz"
    else
        rm -f "$TMP"
        echo "[backup] ERROR: pg_dump failed"
        record_beat false ""
        return 1
    fi
    # Keep only the newest $KEEP files of THIS machine (or unnamed ones on one machine).
    if [ -n "$NODE" ]; then PATTERN="zalo_ai_${NODE}_*.sql.gz"; else PATTERN="zalo_ai_*.sql.gz"; fi
    # shellcheck disable=SC2086
    ls -t "$BACKUP_DIR"/$PATTERN 2>/dev/null \
        | tail -n +$((KEEP + 1)) \
        | while IFS= read -r old; do
            echo "[backup] pruning $old"
            rm -f "$old"
        done
    return 0
}

restore_requested() {
    REQ="$STATE_DIR/restore-request"
    [ -f "$REQ" ] || return 0
    NAME=$(tr -d '\r\n' < "$REQ")
    rm -f "$REQ"
    FILE="$BACKUP_DIR/$NAME"
    case "$NAME" in
        zalo_ai_*.sql.gz) ;;
        *) echo "bad name: $NAME" > "$STATE_DIR/restore-failed"; return 0 ;;
    esac
    if [ ! -f "$FILE" ]; then
        echo "missing: $NAME" > "$STATE_DIR/restore-failed"
        return 0
    fi
    # Keep what this machine had, in case someone needs it back (not pruned automatically).
    SAFE="$BACKUP_DIR/pre_restore_${NODE:-local}_$(date -u +%Y%m%d_%H%M%S).sql.gz"
    dump_to "$SAFE" || echo "[restore] warning: could not save the current data first"
    echo "[restore] $(date -u) — loading $NAME (previous data kept in $(basename "$SAFE"))"
    # One transaction: if anything fails, the database stays exactly as it was.
    if { echo "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"; gunzip -c "$FILE"; } \
        | psql --no-password -q -v ON_ERROR_STOP=1 --single-transaction > /tmp/restore.log 2>&1; then
        echo "$NAME" > "$STATE_DIR/restore-done"
        echo "[restore] done"
    else
        tail -5 /tmp/restore.log > "$STATE_DIR/restore-failed"
        echo "[restore] FAILED: $(cat "$STATE_DIR/restore-failed")"
    fi
}

if [ "${1:-}" = "once" ]; then
    backup_now
    exit $?
fi

echo "[backup] starting — interval=${INTERVAL}s keep=${KEEP} node=${NODE:-single}"
mkdir -p "$STATE_DIR" 2>/dev/null || true
NEXT=0
while true; do
    restore_requested
    NOW=$(date +%s)
    if [ "$NOW" -ge "$NEXT" ]; then
        if is_active; then
            if backup_now; then NEXT=$((NOW + INTERVAL)); else NEXT=$((NOW + 60)); fi
        else
            NEXT=$((NOW + 30))  # standby: nothing to back up; look again soon
        fi
    fi
    sleep 5
done
