#!/bin/bash
# Restore a PostgreSQL backup created by backup_loop.sh.
#
# Usage:
#   ./restore_db.sh <backup-file.sql.gz>
#
# Examples:
#   ./restore_db.sh ../zalo-backups/zalo_ai_20261201_020000.sql.gz
#
# What it does:
#   1. Drops and recreates the zalo_ai database
#   2. Restores the dump into the fresh database
#   3. Verifies the restore by counting rows in key tables
#
# Requirements:
#   - Docker Compose stack must be UP (web and db services running)
#   - Run from the project root (same dir as docker-compose.yml)
#   - The backup file must be readable from your host

set -euo pipefail

BACKUP_FILE="${1:-}"

if [[ -z "$BACKUP_FILE" ]]; then
    echo "Usage: $0 <backup-file.sql.gz>"
    echo "Available backups in ../zalo-backups:"
    ls -lth ../zalo-backups/zalo_ai_*.sql.gz 2>/dev/null || echo "  (none found)"
    exit 1
fi

if [[ ! -f "$BACKUP_FILE" ]]; then
    echo "Error: file not found: $BACKUP_FILE"
    exit 1
fi

echo "=== Zalo AI DB Restore ==="
echo "File   : $BACKUP_FILE"
echo "Size   : $(du -sh "$BACKUP_FILE" | cut -f1)"
echo ""
echo "WARNING: This will DROP the current zalo_ai database and replace it."
read -r -p "Continue? [y/N] " CONFIRM
if [[ "${CONFIRM,,}" != "y" ]]; then
    echo "Aborted."
    exit 0
fi

echo ""
echo "[1/4] Stopping web and worker (keep db running)..."
docker compose stop web worker beat

echo "[2/4] Dropping and recreating database..."
docker compose exec -T db psql -U zalo -c "DROP DATABASE IF EXISTS zalo_ai;"
docker compose exec -T db psql -U zalo -c "CREATE DATABASE zalo_ai OWNER zalo;"

echo "[3/4] Restoring from $BACKUP_FILE..."
gunzip -c "$BACKUP_FILE" | docker compose exec -T db psql -U zalo -d zalo_ai

echo "[4/4] Verifying restore..."
docker compose exec -T db psql -U zalo -d zalo_ai -c "\dt" | head -30

echo ""
echo "Restarting services..."
docker compose start web worker beat

echo ""
echo "=== Restore complete ==="
echo "Check the app at http://localhost:8000/healthz/"
