#!/usr/bin/env bash
# Run from the release checkout on the approved deployment host.
set -euo pipefail
cd "$(dirname "$0")/../.."

TAG="${1:?usage: deploy.sh <image-tag>}"
COMPOSE=(docker compose -f docker-compose.prod.yml --env-file .env.production)
STATE_FILE=.deployed-tag
MIGRATION_PENDING=.deploy-migration-pending

[[ -f .env.production ]] || { echo "Missing .env.production" >&2; exit 1; }
tag_pattern='^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$'
[[ "$TAG" =~ $tag_pattern ]] || { echo "Invalid image tag" >&2; exit 1; }

exec 9>.deploy.lock
flock -n 9 || { echo "Another deploy is in progress" >&2; exit 1; }
if [[ -e "$MIGRATION_PENDING" ]]; then
  echo "A previous migration attempt needs review. See the database recovery runbook." >&2
  exit 1
fi

PREVIOUS=
if [[ -f "$STATE_FILE" ]]; then
  PREVIOUS="$(cat "$STATE_FILE")"
  [[ "$PREVIOUS" =~ $tag_pattern ]] || { echo "Invalid confirmed image tag" >&2; exit 1; }
fi
staged_tag="$(mktemp .deployed-tag.XXXXXX)"
trap 'rm -f -- "$staged_tag"' EXIT
printf '%s\n' "$TAG" > "$staged_tag"

stop_application() {
  "${COMPOSE[@]}" --profile personal stop beat worker web zalo-personal
}

start_and_verify() {
  local domain
  "${COMPOSE[@]}" up -d --remove-orphans --wait --wait-timeout 180 || return 1
  domain=$("${COMPOSE[@]}" exec -T caddy printenv DOMAIN) || return 1
  [[ -n "$domain" ]] || return 1
  deploy/scripts/smoke_test.sh "https://$domain"
}

fail_deploy() {
  echo "Deploy failed: $1" >&2
  if [[ -e "$MIGRATION_PENDING" || -z "$PREVIOUS" ]]; then
    stop_application || echo "Could not stop all application services" >&2
    echo "Review required. Last confirmed tag and backups are retained." >&2
  else
    echo "==> Rolling back to $PREVIOUS"
    export IMAGE_TAG="$PREVIOUS"
    if start_and_verify; then
      echo "==> Rollback verified: $PREVIOUS"
    else
      echo "Rollback did not pass readiness and smoke checks" >&2
      stop_application || echo "Could not stop all application services" >&2
    fi
  fi
  exit 1
}

echo "==> Deploying $TAG (last confirmed: ${PREVIOUS:-none})"
export IMAGE_TAG="$TAG"
# SKIP_PULL=1 lets a rehearsal use locally built images.
[[ "${SKIP_PULL:-0}" == 1 ]] || "${COMPOSE[@]}" pull --quiet --ignore-buildable
"${COMPOSE[@]}" up -d --wait --wait-timeout 180 db redis
"${COMPOSE[@]}" run --rm --no-deps web python manage.py check --deploy --fail-level ERROR

# Quiesce writers before taking the backup used for schema recovery.
stop_application || fail_deploy "could not stop application writers"
deploy/scripts/backup.sh || fail_deploy "database backup failed"

if ! "${COMPOSE[@]}" run --rm --no-deps web python manage.py migrate --check; then
  # Protect against partial/non-atomic migrations, including across retries.
  printf '%s\n' "$TAG" > "$MIGRATION_PENDING" || fail_deploy "could not record migration attempt"
  "${COMPOSE[@]}" run --rm --no-deps web python manage.py migrate --noinput \
    || fail_deploy "database migration failed"
fi

start_and_verify || fail_deploy "readiness or smoke check failed"
mv -f -- "$staged_tag" "$STATE_FILE"
rm -f -- "$MIGRATION_PENDING"
echo "==> Confirmed release: $TAG"
