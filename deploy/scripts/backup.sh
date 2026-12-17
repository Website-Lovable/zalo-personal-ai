#!/usr/bin/env bash
# Write and verify a compressed PostgreSQL dump before publishing the filename.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."

KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
[[ "$KEEP_DAYS" =~ ^[0-9]+$ ]] || { echo "Invalid BACKUP_KEEP_DAYS" >&2; exit 1; }
# Compose interpolates image tags during exec even though it does not start any image.
export IMAGE_TAG="${IMAGE_TAG:-backup}"
mkdir -p -m 700 backups
chmod 700 backups
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
TMP="$(mktemp "backups/.zalo_ai-$STAMP.XXXXXXXX")"
trap 'rm -f -- "$TMP"' EXIT

docker compose -f docker-compose.prod.yml --env-file .env.production exec -T db \
  sh -c 'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --format=plain' \
  | gzip -9 > "$TMP"
gzip -dc "$TMP" | tail -n 8 | grep -Fx -- '-- PostgreSQL database dump complete' >/dev/null
FILE="backups/${TMP##*/.}.sql.gz"
ln -- "$TMP" "$FILE"
echo "Backup written and validated: $FILE"

find backups -name 'zalo_ai-*.sql.gz' -mtime "+$KEEP_DAYS" -print -delete
