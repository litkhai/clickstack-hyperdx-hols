#!/usr/bin/env bash
# Does changing HYPERDX_OTEL_EXPORTER_TABLES_TTL change tables that exist? Start ClickStack with 72h, then again on the same data with 168h.
set -euo pipefail
name=retention-env volume=retention-env-data
trap 'docker rm -f $name >/dev/null 2>&1; docker volume rm $volume >/dev/null 2>&1' EXIT
for ttl in 72h 168h; do
    docker rm -f $name >/dev/null 2>&1 || true
    docker run -d --name $name --cpus 2 --memory 3g -e HYPERDX_OTEL_EXPORTER_TABLES_TTL=$ttl -v $volume:/var/lib/clickhouse \
        clickhouse/clickstack-all-in-one:2.49.0 >/dev/null
    for _ in $(seq 40); do
        n=$(docker exec $name clickhouse-client -q "SELECT count() FROM system.tables WHERE database = 'default'" 2>/dev/null || echo 0)
        [ "$n" -ge 11 ] && break; sleep 2
    done
    sleep 8   # time for the collector to finish its migrations
    echo "== HYPERDX_OTEL_EXPORTER_TABLES_TTL=$ttl"
    docker exec $name clickhouse-client -q "SELECT name, extract(engine_full, 'TTL (.*?) SETTINGS') FROM system.tables
        WHERE database = 'default' AND name IN ('otel_logs', 'otel_logs_kv_rollup_15m', 'otel_traces', 'otel_metrics_sum') ORDER BY name FORMAT PrettyCompactMonoBlock"
done
