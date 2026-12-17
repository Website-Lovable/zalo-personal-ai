#!/usr/bin/env bash
# Restore a trusted project backup into a new database for verification.
set -euo pipefail

stack="${1:-}"
case "$stack" in
  --staging|--production) shift ;;
  *) stack=--development ;;
esac
if [[ $# != 1 || ! -f "$1" ]]; then
  echo "Usage: restore_db.sh [--staging|--production] <backup.sql.gz>" >&2
  exit 2
fi
backup="$(realpath -- "$1")"
cd "$(dirname "$0")/../.."

case "$stack" in
  --staging)
    compose=(docker compose -p zalo-ai-staging -f docker-compose.staging.yml --env-file .env.staging)
    ;;
  --production)
    export IMAGE_TAG="${IMAGE_TAG:-restore}"
    compose=(docker compose -f docker-compose.prod.yml --env-file .env.production)
    ;;
  --development)
    compose=(docker compose -f docker-compose.yml)
    ;;
esac

# Validate the gzip stream and PostgreSQL completion marker before creating a database.
gzip -dc "$backup" | tail -n 8 | grep -Fx -- '-- PostgreSQL database dump complete' >/dev/null \
  || { echo "Backup is incomplete or corrupt" >&2; exit 1; }

target="restore_$(date -u +%Y%m%d_%H%M%S)_${RANDOM}_$$"
run_in_database() {
  "${compose[@]}" exec -T db sh -c '
    program=$1
    shift
    exec "$program" -U "$POSTGRES_USER" "$@"
  ' sh "$@"
}

run_in_database createdb --template=template0 "$target"
cleanup() {
  run_in_database dropdb --if-exists "$target" \
    || echo "Could not remove failed restore database: $target" >&2
}
trap cleanup EXIT

gzip -dc "$backup" | run_in_database psql -X -q -v ON_ERROR_STOP=1 -v VERBOSITY=terse \
  --single-transaction -d "$target" -f -

counts="$(run_in_database psql -XAt -v ON_ERROR_STOP=1 -d "$target" -c '
  SELECT (SELECT count(*) FROM django_migrations),
         (SELECT count(*) FROM accounts_tenant),
         (SELECT count(*) FROM contacts_contact),
         (SELECT count(*) FROM conversations_conversation),
         (SELECT count(*) FROM conversations_message);
')"
if [[ "${counts%%|*}" -lt 1 ]]; then
  echo "Restored database has no recorded Django migrations" >&2
  exit 1
fi
trap - EXIT
echo "Restored database: $target"
echo "Migrations | Tenants | Contacts | Conversations | Messages: $counts"
