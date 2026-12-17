#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."

action=${1:-}
case "$action" in
  check|up|smoke|ps|down) ;;
  *) printf 'Usage: %s {check|up|smoke|ps|down}\n' "$0" >&2; exit 2 ;;
esac

# Compose gives shell variables priority over the selected env file.
unset STAGING_POSTGRES_PASSWORD STAGING_DJANGO_KEY STAGING_JWT_KEY
unset STAGING_FERNET_KEY STAGING_DEMO_PASSWORD STAGING_SIDECAR_KEY

if [[ ! -e .env.staging && ( "$action" == check || "$action" == up ) ]]; then
  umask 077
  temporary_env=$(mktemp .env.staging.XXXXXX)
  trap 'rm -f "$temporary_env"' EXIT
  python3 - > "$temporary_env" <<'PY'
import secrets

for name in ("POSTGRES_PASSWORD", "DJANGO_KEY", "JWT_KEY", "DEMO_PASSWORD", "SIDECAR_KEY"):
    print(f"STAGING_{name}={secrets.token_hex(32)}")
print(f"STAGING_FERNET_KEY={secrets.token_urlsafe(32)}=")
PY
  # Publish a complete file atomically if another invocation has not created it.
  ln "$temporary_env" .env.staging 2>/dev/null || test -f .env.staging
fi

if [[ ! -f .env.staging || -L .env.staging || "$(stat -c '%a' .env.staging)" != 600 ]]; then
  printf 'Expected a regular staging-only .env.staging file with mode 600.\n' >&2
  exit 1
fi

compose=(docker compose -p zalo-ai-staging --env-file .env.staging -f docker-compose.staging.yml)

if [[ "$action" == check || "$action" == up ]]; then
  "${compose[@]}" config --no-env-resolution --format json | python3 deploy/scripts/check_staging.py
fi

case "$action" in
  check) ;;
  up)
    app_ca=()
    sidecar_ca=()
    if [[ -n "${CODEX_PROXY_CERT:-}" ]]; then
      test -r "$CODEX_PROXY_CERT"
      app_ca=(--secret "id=pip_ca,src=$CODEX_PROXY_CERT")
      sidecar_ca=(--secret "id=npm_ca,src=$CODEX_PROXY_CERT")
    fi
    docker build "${app_ca[@]}" --build-arg INSTALL_DEV=false \
      --build-arg "GIT_SHA=$(git rev-parse --short HEAD)" -t zalo-ai-staging:web .
    docker build "${sidecar_ca[@]}" -t zalo-ai-staging:sidecar sidecar/zalo-personal
    "${compose[@]}" up -d --no-build --wait --wait-timeout 180
    ;;
  smoke)
    "${compose[@]}" exec -T web python - <<'PY'
import json
import os
from urllib.request import Request, urlopen

base = "http://127.0.0.1:8000"
with urlopen(f"{base}/readyz/", timeout=5) as response:
    if json.load(response)["checks"] != {"database": "ok", "redis": "ok"}:
        raise SystemExit("Staging DB or Redis is not ready")
with urlopen(f"{base}/app/", timeout=5) as response:
    if "Trợ lý Zalo AI".encode() not in response.read():
        raise SystemExit("Staging app returned an unexpected page")
print("Web, PostgreSQL and Redis OK")

body = json.dumps({"username": "demo_owner", "password": os.environ["STAGING_DEMO_PASSWORD"]})
login = Request(f"{base}/api/auth/login/", body.encode(), {"Content-Type": "application/json"})
with urlopen(login, timeout=5) as response:
    token = json.load(response)["access"]
contacts = Request(f"{base}/api/contacts/", headers={"Authorization": f"Bearer {token}"})
with urlopen(contacts, timeout=5) as response:
    results = json.load(response)["results"]
if not results or any(contact["data_origin"] != "demo" for contact in results):
    raise SystemExit("Expected synthetic contacts for the demo account")
print("Demo sign-in and contacts OK")
PY
    "${compose[@]}" exec -T web python manage.py shell -c '
import time
from common.observability import heartbeat_age_seconds
for _ in range(80):
    age = heartbeat_age_seconds()
    if age is not None and age < 75:
        print("Celery beat → worker → Redis OK")
        break
    time.sleep(1)
else:
    raise SystemExit("No recent staging Celery heartbeat")
'
    "${compose[@]}" exec -T sidecar node --input-type=module - <<'JS'
import assert from "node:assert/strict";
import { signedHeaders } from "./src/signing.js";
const res = await fetch("http://127.0.0.1:3100/healthz");
assert.equal(res.status, 200);
assert.equal((await res.json()).active, false);
const body = JSON.stringify({thread_id: "synthetic-thread", text: "staging check"});
const send = await fetch("http://127.0.0.1:3100/v1/sessions/00000000-0000-4000-8000-000000000001/send", {
  method: "POST",
  headers: signedHeaders(process.env.ZALO_PERSONAL_SIDECAR_SECRET, body),
  body,
});
assert.equal(send.status, 409);
assert.equal((await send.json()).error, "standby");
console.log("Sidecar healthy and refuses sends while fenced");
JS
    ;;
  ps|down) "${compose[@]}" "$action" ;;
esac
