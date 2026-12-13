#!/usr/bin/env bash
# Bring the lab up from nothing: container, data, local test user, staging source, two dashboards.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$here"
[ -f .env ] || cp .env.example .env
set -a; . ./.env; set +a
docker compose up -d
echo "waiting for ClickHouse and HyperDX (up to 6 min)..."
for _ in $(seq 1 72); do
    curl -fs -m 5 "http://localhost:${DASHVARS_CH_HTTP_PORT:-29123}/ping" >/dev/null 2>&1 \
      && curl -fs -m 5 "http://localhost:${DASHVARS_API_PORT:-29000}/health" >/dev/null 2>&1 && break
    sleep 5
done
ch() { docker exec -i dashvars-lab clickhouse-client -n "$@"; }
# The data is relative to now(): load it once per volume (a second load would add a second copy).
have=$(ch -q "SELECT count() FROM default.otel_traces WHERE ServiceName = 'cart'")
if [ "$have" = "0" ]; then ch < sql/01-data.sql; ch < sql/02-unlisted-service.sql; fi
python3 bin/explore.py     # registers the local test user on first run, lists sources
python3 bin/setup.py       # staging source + the two dashboards (recreated on each run)
echo "open http://localhost:${DASHVARS_UI_PORT:-29080}/dashboards (test user in .env)"
