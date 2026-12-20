#!/usr/bin/env bash
# Bring the lab up from nothing: container, data, local test user and its personal access key (.env).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$here"
[ -f .env ] || cp .env.example .env
set -a; . ./.env; set +a
docker compose up -d
echo "waiting for ClickHouse and HyperDX (up to 6 min)..."
for _ in $(seq 1 72); do
    curl -fs -m 5 "http://localhost:${MCPLAB_CH_HTTP_PORT:-29323}/ping" >/dev/null 2>&1 \
      && curl -fs -m 5 "http://localhost:${MCPLAB_API_PORT:-29300}/health" >/dev/null 2>&1 && break
    sleep 5
done
ch() { docker exec -i mcp-lab clickhouse-client -n "$@"; }
# The data is relative to now(): load it once per volume.
have=$(ch -q "SELECT count() FROM default.otel_logs WHERE ServiceName = 'payment'")
if [ "$have" = "0" ]; then ch < sql/01-data.sql; fi
python3 bin/explore.py
echo "MCP endpoint: http://localhost:${MCPLAB_API_PORT:-29300}/mcp (personal access key in .env as MCPLAB_PERSONAL_KEY)"
