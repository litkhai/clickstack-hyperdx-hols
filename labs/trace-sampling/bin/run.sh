#!/usr/bin/env bash
# One measured run: empty the tables, send 60 s of traffic, wait for the last tail decision, print the results.
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
set -a; . ./.env; set +a
ch() { docker exec -i sampling-clickstack clickhouse-client -n "$@"; }
for db in all head tail split short; do echo "TRUNCATE TABLE s_$db.otel_traces;"; done | ch
echo "== generator"
python3 bin/generate.py --port "$SAMPLING_OTLP_PORT" "$@"
# decision_wait is 10 s, plus the exporter's flush: wait until no table has grown for 5 s, at least 14 s.
sleep 9; prev=-1
for _ in $(seq 1 12); do
    sleep 5
    now=$(ch -q "SELECT sum(total_rows) FROM system.tables WHERE name = 'otel_traces' AND database LIKE 's\\_%'")
    [ "$now" = "$prev" ] && break; prev=$now
done
ch < sql/02-results.sql
