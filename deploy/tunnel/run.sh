#!/bin/sh
# Start cloudflared while this machine's Django says it is the leader; stop it otherwise.
#   TUNNEL_TOKEN  — token of the existing tunnel "appzalo" (read by cloudflared itself)
#   STATUS_URL    — this machine's /cluster/status/ (default http://web:8000/cluster/status/)
#   ORIGIN        — where the site is served (default http://web:8000)
# With CLUSTER_ENABLED off Django always answers leader=true, so this is a plain tunnel.
set -u
STATUS_URL=${STATUS_URL:-http://web:8000/cluster/status/}
ORIGIN=${ORIGIN:-http://web:8000}
if [ -z "${TUNNEL_TOKEN:-}" ]; then
    echo "[tunnel] TUNNEL_TOKEN is empty: set CLOUDFLARE_TUNNEL_TOKEN in .env" >&2
    exec sleep 2147483647
fi
cat > /tmp/config.yml <<CFG
ingress:
  - service: ${ORIGIN}
CFG

pid=""
misses=0

leader() { wget -q -T 3 -O - "$STATUS_URL" 2>/dev/null | grep -q '"leader": true'; }
running() { [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; }
stop() {
    if running; then
        echo "[tunnel] $(date -u) standby: stopping cloudflared"
        kill -TERM "$pid" 2>/dev/null
        wait "$pid" 2>/dev/null
    fi
    pid=""
}
trap 'stop; exit 0' TERM INT

while true; do
    if leader; then
        misses=0
        if ! running; then
            echo "[tunnel] $(date -u) active: starting cloudflared -> ${ORIGIN}"
            cloudflared tunnel --no-autoupdate --config /tmp/config.yml run &
            pid=$!
        fi
    else
        misses=$((misses + 1))
        # Two misses in a row (~6 s): one slow answer must not drop every visitor.
        [ "$misses" -ge 2 ] && stop
    fi
    sleep 3 &
    wait $!
done
