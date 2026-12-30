#!/usr/bin/env bash
# Start ClickStack, run 120,000 queries (1 to 2 minutes) against its ClickHouse, and turn the server's own logs and spans into one day of data.
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
docker compose up -d --wait
docker exec retention-clickstack sh -c 'clickhouse-benchmark --opentelemetry_start_trace_probability=0.5 --randomize \
    --continue_on_errors -c 6 -i 120000 < /lab/workload.sql 2>&1 | grep QPS | tail -1'
docker exec retention-clickstack clickhouse-client -q "SYSTEM FLUSH LOGS"
docker exec -i retention-clickstack clickhouse-client -n < sql/01-source.sql
