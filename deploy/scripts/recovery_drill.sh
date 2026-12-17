#!/usr/bin/env bash
# Exercise deployment and recovery using disposable services and synthetic data.
set -euo pipefail
umask 077
repo="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$repo"
mkdir -p -m 700 backups
work="$(mktemp -d "$repo/backups/.recovery-drill.XXXXXXXX")"
suffix="${work##*.}"
export COMPOSE_PROJECT_NAME="zalo-recovery-${suffix,,}"
unset COMPOSE_PROFILES
export SKIP_PULL=1
image="$COMPOSE_PROJECT_NAME"
compose=(docker compose --env-file .env.production -f docker-compose.prod.yml)

cleanup() {
  if [[ -f "$work/docker-compose.prod.yml" ]]; then
    (cd "$work" && IMAGE_TAG=stable "${compose[@]}" down --volumes --remove-orphans) \
      >/dev/null 2>&1 || true
  fi
  docker image rm "$image:stable" "$image:candidate" "$image:migration-error" >/dev/null 2>&1 || true
  rm -rf -- "$work"
}
trap cleanup EXIT
cd "$work"
mkdir -p deploy/scripts image
cp "$repo"/deploy/scripts/{backup.sh,check_staging.py,deploy.sh,restore_db.sh,staging.sh} deploy/scripts/
cp "$repo/docker-compose.staging.yml" .
bash deploy/scripts/staging.sh check
: > .env.production
docker compose -p zalo-ai-staging -f docker-compose.staging.yml --env-file .env.staging config --format json \
  | python3 -c '
import json
import sys

project = sys.argv[1]
config = json.load(sys.stdin)
config["name"] = project
config["networks"]["sandbox"]["name"] = f"{project}_sandbox"
config["volumes"]["staging-db"]["name"] = f"{project}_staging-db"
services = config["services"]
for name in ("web", "worker", "beat"):
    services[name]["image"] = project + ":${IMAGE_TAG}"
services["web"]["command"] = ["daphne", "-b", "0.0.0.0", "-p", "8000", "config.asgi:application"]
services["caddy"] = {
    "image": services["redis"]["image"],
    "command": ["sleep", "infinity"],
    "environment": {"DOMAIN": "recovery.invalid"},
    "networks": {"sandbox": {}},
    "depends_on": {"web": {"condition": "service_healthy"}},
}
services["zalo-personal"] = services.pop("sidecar")
services["zalo-personal"]["profiles"] = ["personal"]
json.dump(config, sys.stdout)
' "$image" > docker-compose.prod.yml

# Keep the exact deployment controller; substitute the public probe with an internal
# HTTP check and a deterministic failure for one healthy synthetic candidate.
cat > deploy/scripts/smoke_test.sh <<'SH'
#!/usr/bin/env bash
set -euo pipefail
[[ "$1" == https://recovery.invalid ]]
docker compose --env-file .env.production -f docker-compose.prod.yml exec -T web python - <<'PY'
import json
from urllib.request import urlopen

with urlopen("http://127.0.0.1:8000/readyz/", timeout=5) as response:
    assert json.load(response)["checks"] == {"database": "ok", "redis": "ok"}
with urlopen("http://127.0.0.1:8000/app/", timeout=5) as response:
    assert "Trợ lý Zalo AI".encode() in response.read()
PY
printf '%s\n' "$IMAGE_TAG" >> smoke-checked
if [[ "$IMAGE_TAG" == candidate && -e reject-candidate ]]; then
  echo "Synthetic smoke failure after real readiness checks"
  exit 1
fi
SH
chmod u+x deploy/scripts/smoke_test.sh

docker tag zalo-ai-staging:web "$image:stable"
docker build --network none -t "$image:candidate" -f - image <<'DOCKER'
FROM zalo-ai-staging:web
ENV APP_VERSION=recovery-candidate
DOCKER
mkdir -p image/recovery_failure/migrations
touch image/recovery_failure/{__init__.py,migrations/__init__.py}
cat > image/recovery_failure/migrations/0001_marker.py <<'PY'
from django.db import migrations


class Migration(migrations.Migration):
    operations = [
        migrations.RunSQL("CREATE TABLE recovery_drill_marker (id integer PRIMARY KEY)")
    ]
PY
cat > image/recovery_failure/migrations/0002_error.py <<'PY'
from django.db import migrations


def fail(apps, schema_editor):
    raise RuntimeError("Synthetic migration failure")


class Migration(migrations.Migration):
    dependencies = [("recovery_failure", "0001_marker")]
    operations = [migrations.RunPython(fail)]
PY
docker build --network none -t "$image:migration-error" -f - image <<'DOCKER'
FROM zalo-ai-staging:web
COPY --chown=app:app recovery_failure /app/recovery_failure
RUN printf '\nINSTALLED_APPS += ["recovery_failure"]\n' >> /app/config/settings/development.py
DOCKER

export IMAGE_TAG=stable
bash deploy/scripts/deploy.sh stable
"${compose[@]}" exec -T web python manage.py shell -c '
import os
from django.core.management import call_command
call_command("seed_demo", password=os.environ["STAGING_DEMO_PASSWORD"])
'

database_query() {
  "${compose[@]}" exec -T db psql -U staging -d "$1" -XAt -v ON_ERROR_STOP=1 -c "$2"
}

fingerprint="
SELECT md5(concat(
  (SELECT jsonb_agg(to_jsonb(t) ORDER BY t.id) FROM django_migrations t),
  (SELECT jsonb_agg(to_jsonb(t) ORDER BY t.id) FROM accounts_tenant t),
  (SELECT jsonb_agg(to_jsonb(t) ORDER BY t.id) FROM contacts_contact t),
  (SELECT jsonb_agg(to_jsonb(t) ORDER BY t.id) FROM conversations_conversation t),
  (SELECT jsonb_agg(to_jsonb(t) ORDER BY t.id) FROM conversations_message t)
));"
source_before="$(database_query staging "$fingerprint")"

touch reject-candidate
started=$SECONDS
if bash deploy/scripts/deploy.sh candidate > rollback.log 2>&1; then
  echo "Expected a failed candidate deployment" >&2
  exit 1
fi
cat rollback.log
grep -Fx 'Synthetic smoke failure after real readiness checks' rollback.log
grep -Fx '==> Rollback verified: stable' rollback.log
[[ "$(tail -n 2 smoke-checked)" == $'candidate\nstable' && "$(cat .deployed-tag)" == stable ]]
[[ "$(docker inspect --format '{{.Config.Image}}' "$("${compose[@]}" ps -q web)")" == "$image:stable" ]]
echo "Healthy candidate rejected and stable release verified in $((SECONDS - started))s"

started=$SECONDS
backup="$(sed -n 's/^Backup written and validated: //p' rollback.log)"
[[ -f "$backup" ]]
# restore_db.sh reads the production Compose file of this isolated fixture.
restore_output="$(bash deploy/scripts/restore_db.sh --production "$backup")"
printf '%s\n' "$restore_output"
target="$(sed -n 's/^Restored database: //p' <<< "$restore_output")"
[[ "$(database_query "$target" "$fingerprint")" == "$source_before" ]]
echo "Restored synthetic records match the source snapshot in $((SECONDS - started))s"

list_databases="SELECT datname FROM pg_database WHERE datname LIKE 'restore_%' ORDER BY datname;"
before="$(database_query staging "$list_databases")"
head -c 16 "$backup" > truncated.sql.gz
printf "SELECT no_such_column;\n-- PostgreSQL database dump complete\n" | gzip > invalid.sql.gz
for broken in truncated.sql.gz invalid.sql.gz; do
  if bash deploy/scripts/restore_db.sh --production "$broken"; then
    echo "Expected restore to reject $broken" >&2
    exit 1
  fi
  [[ "$(database_query staging "$list_databases")" == "$before" ]]
  [[ "$(database_query staging "$fingerprint")" == "$source_before" ]]
done
echo "Rejected truncated gzip and SQL error while preserving the active database"

rm reject-candidate
bash deploy/scripts/deploy.sh candidate
[[ "$(cat .deployed-tag)" == candidate ]]
if bash deploy/scripts/deploy.sh migration-error > migration-error.log 2>&1; then
  echo "Expected a failed migration" >&2
  exit 1
fi
cat migration-error.log
grep -F 'Synthetic migration failure' migration-error.log
[[ "$(cat .deployed-tag)" == candidate && -f .deploy-migration-pending ]]
[[ -z "$("${compose[@]}" ps --status running -q web)" ]]
[[ "$(database_query staging "SELECT to_regclass('recovery_drill_marker')")" == recovery_drill_marker ]]
if bash deploy/scripts/deploy.sh stable > blocked-retry.log 2>&1; then
  echo "Expected a blocked deploy while database recovery is pending" >&2
  exit 1
fi
grep -F 'A previous migration attempt needs review' blocked-retry.log
echo "Migration failure preserved the confirmed release record and blocked another deploy"

# Rehearse the operator's cutover only after confirming the pre-migration backup.
backup="$(sed -n 's/^Backup written and validated: //p' migration-error.log)"
restore_output="$(bash deploy/scripts/restore_db.sh --production "$backup")"
printf '%s\n' "$restore_output"
target="$(sed -n 's/^Restored database: //p' <<< "$restore_output")"
[[ "$(database_query "$target" "$fingerprint")" == "$source_before" ]]
python3 - "$target" <<'PY'
import json
import sys
from pathlib import Path

path = Path("docker-compose.prod.yml")
config = json.loads(path.read_text())
for name in ("web", "worker", "beat"):
    env = config["services"][name]["environment"]
    env["DATABASE_URL"] = env["DATABASE_URL"].rsplit("/", 1)[0] + "/" + sys.argv[1]
path.write_text(json.dumps(config))
PY
export IMAGE_TAG=candidate
"${compose[@]}" up -d --wait --wait-timeout 180
deploy/scripts/smoke_test.sh https://recovery.invalid
actual_db=$("${compose[@]}" exec -T web python manage.py shell -c '
from django.db import connection
with connection.cursor() as cursor:
    cursor.execute("SELECT current_database()")
    print(cursor.fetchone()[0])
' | tail -n 1)
[[ "$actual_db" == "$target" ]]
[[ "$(database_query staging "SELECT to_regclass('recovery_drill_marker')")" == recovery_drill_marker ]]
echo "Verified cutover to the restored database and preserved the original database"
