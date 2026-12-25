#!/usr/bin/env bash
# One positive (P) and one negative (N) SQL check per scenario, on the last hour of telemetry.
#   bin/check.sh             after about 8 minutes of traffic, when payments have stopped
#   bin/check.sh --restock   also restarts the shop (scenario 4's fix) and checks that payments resume
# Needs curl and docker. The last 30 seconds are left out: a trace's spans arrive in several batches.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
env_file="$here/../../_base/.env"
set -a; . "$env_file"; set +a
pass=0; fail=0

q() { curl -sS --fail-with-body --user "$CH_USER:$CH_PASSWORD" "$CH_URL/?database=$CH_DATABASE&default_format=TSV" --data-binary "$1"; }
report() { if [ "$1" = ok ]; then echo "PASS $2"; pass=$((pass + 1)); else echo "FAIL $2"; fail=$((fail + 1)); fi; }
eq() { [ "$3" = "$4" ] && report ok "$1 $2: $4" || report no "$1 $2: expected $3, got $4"; }
gt() { [ "${4:-0}" -gt "$3" ] 2>/dev/null && report ok "$1 $2: $4 (> $3)" || report no "$1 $2: expected > $3, got $4"; }

T="Timestamp BETWEEN now() - INTERVAL 1 HOUR AND now() - INTERVAL 30 SECOND"
EDGES="SELECT DISTINCT c.ServiceName AS caller, s.ServiceName AS callee FROM otel_traces s
       INNER JOIN otel_traces c ON c.TraceId = s.TraceId AND c.SpanId = s.ParentSpanId
       WHERE s.SpanKind = 'Server' AND c.SpanKind = 'Client' AND s.$T"
PAID="SELECT TraceId FROM otel_traces WHERE ServiceName = 'payment-service' AND SpanKind = 'Server' AND $T"
NO_STOCK="SELECT TraceId FROM otel_traces WHERE ServiceName = 'inventory-service' AND StatusMessage = 'Insufficient stock' AND $T"

echo "# $(date -u +%FT%TZ)  ClickHouse $(q 'SELECT version()'), ClickStack/HyperDX $(docker exec clickstack-local printenv CODE_VERSION 2>/dev/null || echo 'n/a (not the local container)')"

gt C0 "spans from the three services" 1000 "$(q "SELECT count() FROM otel_traces WHERE ServiceName IN ('sample-ecommerce-app','inventory-service','payment-service') AND $T")"
gt C0 "http_requests_total data points" 0 "$(q "SELECT count() FROM otel_metrics_sum WHERE ServiceName = 'sample-ecommerce-app' AND MetricName = 'http_requests_total' AND TimeUnix >= now() - INTERVAL 1 HOUR")"

echo "## 1 service map"
eq 1P "calls between services" "sample-ecommerce-app>inventory-service,sample-ecommerce-app>payment-service" \
    "$(q "SELECT arrayStringConcat(arraySort(groupArray(caller || '>' || callee)), ',') FROM ($EDGES)")"
eq 1N "calls made by inventory-service or payment-service" 0 \
    "$(q "SELECT count() FROM ($EDGES) WHERE caller IN ('inventory-service','payment-service')")"

echo "## 2 slow checkout"
gt 2P "payment_gateway_call, % of the paid checkouts' time" 50 \
    "$(q "SELECT toUInt32(100 * sumIf(Duration, SpanName = 'payment_gateway_call') / sumIf(Duration, ParentSpanId = '')) FROM otel_traces WHERE TraceId IN ($PAID)")"
eq 2N "payment spans in GET /products traces ($(q "SELECT count() FROM otel_traces WHERE SpanName = 'GET /products' AND ParentSpanId = '' AND $T") traces)" 0 \
    "$(q "SELECT count() FROM otel_traces WHERE ServiceName = 'payment-service' AND TraceId IN (SELECT TraceId FROM otel_traces WHERE SpanName = 'GET /products' AND ParentSpanId = '' AND $T)")"

echo "## 3 failed add-to-cart"
CART="SELECT toUInt32(c.SpanAttributes['product.id']) AS id, r.SpanAttributes['http.status_code'] = '503' AS failed
      FROM otel_traces c INNER JOIN otel_traces r ON r.TraceId = c.TraceId AND r.ParentSpanId = ''
      WHERE c.SpanName = 'add_to_cart' AND c.$T"
eq 3P "products 6-10, % of $(q "SELECT countIf(id > 5) FROM ($CART)") requests that fail with 503" 100 "$(q "SELECT 100 * countIf(id > 5 AND failed) / countIf(id > 5) FROM ($CART)")"
eq 3N "products 1-5, 503s in $(q "SELECT countIf(id <= 5) FROM ($CART)") requests" 0 "$(q "SELECT countIf(id <= 5 AND failed) FROM ($CART)")"

echo "## 4 payments stop"
n=$(q "SELECT uniq(TraceId) FROM ($NO_STOCK)")
gt 4P "error logs 'Failed to reserve inventory' that lead to an 'Insufficient stock' span" 0 \
    "$(q "SELECT count() FROM otel_logs WHERE Body LIKE 'Failed to reserve inventory%' AND TraceId IN ($NO_STOCK)")"
[ "${n:-0}" -gt 0 ] || report no "4N has no failed reservation to look at"
eq 4N "payment spans in those $n traces" 0 "$(q "SELECT count() FROM otel_traces WHERE ServiceName = 'payment-service' AND TraceId IN ($NO_STOCK)")"

if [ "${1:-}" = "--restock" ]; then
    echo "## 4 fix: restart inventory-service and sample-app"
    (set -o pipefail; cd "$here" && docker compose --env-file "$env_file" restart inventory-service sample-app 2>&1 | sed "s/^/  /") || report no "4F the restart failed"
    t0=$(q "SELECT toUnixTimestamp(now())")
    sleep 90
    gt 4F "payments in the 90 s after the restart" 0 \
        "$(q "SELECT count() FROM otel_traces WHERE ServiceName = 'payment-service' AND SpanKind = 'Server' AND Timestamp >= toDateTime($t0)")"
fi

echo "# $pass passed, $fail failed"
[ "$fail" -eq 0 ]
