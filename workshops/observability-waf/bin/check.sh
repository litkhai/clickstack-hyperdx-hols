#!/usr/bin/env bash
# One positive (P) and one negative (N) SQL check per scenario, on the last hour of telemetry.
#   bin/check.sh             after at least 6 minutes of generation, so one flood is in the data
# Needs curl and docker. The last 30 seconds are left out: a trace's spans arrive in several batches.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
set -a; . "$here/../../_base/.env"; set +a
pass=0; fail=0

q() { curl -sS --fail-with-body --user "$CH_USER:$CH_PASSWORD" "$CH_URL/?database=$CH_DATABASE&default_format=TSV" --data-binary "$1"; }
report() { if [ "$1" = ok ]; then echo "PASS $2"; pass=$((pass + 1)); else echo "FAIL $2"; fail=$((fail + 1)); fi; }
eq() { [ "$3" = "$4" ] && report ok "$1 $2: $4" || report no "$1 $2: expected $3, got $4"; }
gt() { [ "${4:-0}" -gt "$3" ] 2>/dev/null && report ok "$1 $2: $4 (> $3)" || report no "$1 $2: expected > $3, got $4"; }

T="Timestamp BETWEEN now() - INTERVAL 1 HOUR AND now() - INTERVAL 30 SECOND"
VERDICTS="SELECT TraceId, anyIf(SpanAttributes['waf.is_attack'], SpanName = 'waf.request') AS attack,
                 anyIf(SpanAttributes['waf.action'], SpanName = 'waf.decision') AS action
          FROM otel_traces WHERE SpanName IN ('waf.request', 'waf.decision') AND $T GROUP BY TraceId
          HAVING attack != '' AND action != ''"
MISSED="SELECT TraceId FROM otel_traces WHERE SpanAttributes['security.false_negative'] = 'true' AND $T"
BLOCKED="SELECT TraceId FROM otel_traces WHERE SpanName = 'waf.decision' AND SpanAttributes['waf.action'] = 'block' AND $T"
BACKEND="SpanKind = 'Server' AND SpanName != 'waf.request'"
EDGES="SELECT DISTINCT c.ServiceName AS caller, s.ServiceName AS callee FROM otel_traces s
       INNER JOIN otel_traces c ON c.TraceId = s.TraceId AND c.SpanId = s.ParentSpanId
       WHERE s.SpanKind = 'Server' AND c.SpanKind = 'Client' AND s.$T"
SOURCES="SELECT toStartOfMinute(Timestamp) AS m, SpanAttributes['client.ip'] AS ip, count() AS n
         FROM otel_traces WHERE SpanName = 'waf.request' AND $T GROUP BY m, ip"
FLOODERS="'203.0.113.1','203.0.113.2','203.0.113.3','198.51.100.1','198.51.100.2'"

echo "# $(date -u +%FT%TZ)  ClickHouse $(q 'SELECT version()'), ClickStack/HyperDX $(docker exec clickstack-local printenv CODE_VERSION 2>/dev/null || echo 'n/a (not the local container)')"
gt C0 "requests through the three WAFs" 10000 "$(q "SELECT count() FROM otel_traces WHERE SpanName = 'waf.request' AND $T")"

echo "## 1 attacks and verdicts"
gt 1P "attack requests blocked, % of $(q "SELECT countIf(attack = 'true') FROM ($VERDICTS)")" 90 \
    "$(q "SELECT toUInt32(100 * countIf(attack = 'true' AND action = 'block') / countIf(attack = 'true')) FROM ($VERDICTS)")"
eq 1N "normal requests blocked, of $(q "SELECT countIf(attack = 'false') FROM ($VERDICTS)")" 0 \
    "$(q "SELECT countIf(attack = 'false' AND action = 'block') FROM ($VERDICTS)")"

echo "## 2 missed attacks"
missed=$(q "SELECT uniq(TraceId) FROM ($MISSED)")
[ "${missed:-0}" -gt 0 ] || report no "2P has no missed attack to look at"
eq 2P "missed attacks handled by a backend service, of $missed" "$missed" \
    "$(q "SELECT uniq(TraceId) FROM otel_traces WHERE $BACKEND AND TraceId IN ($MISSED) AND Timestamp >= now() - INTERVAL 1 HOUR")"
eq 2N "backend spans in the $(q "SELECT uniq(TraceId) FROM ($BLOCKED)") blocked traces" 0 \
    "$(q "SELECT count() FROM otel_traces WHERE $BACKEND AND TraceId IN ($BLOCKED)")"

echo "## 3 flood"
eq 3P "sources above 50 requests a minute" "198.51.100.1,198.51.100.2,203.0.113.1,203.0.113.2,203.0.113.3" \
    "$(q "SELECT arrayStringConcat(arraySort(groupUniqArray(ip)), ',') FROM ($SOURCES) WHERE n > 50")"
gt 3N "other sources, none above 5 a minute (highest: $(q "SELECT max(n) FROM ($SOURCES) WHERE ip NOT IN ($FLOODERS)"))" 0 \
    "$(q "SELECT if(max(n) <= 5, uniq(ip), 0) FROM ($SOURCES) WHERE ip NOT IN ($FLOODERS)")"

echo "## 4 who depends on analytics-service"
eq 4P "backend services that call it" "fraud-detection-service,pricing-service,recommendation-service" \
    "$(q "SELECT arrayStringConcat(arraySort(groupArray(caller)), ',') FROM ($EDGES) WHERE callee = 'analytics-service' AND caller NOT IN ('aws-waf','azure-waf','gcp-cloud-armor')")"
eq 4N "services it calls" 0 "$(q "SELECT count() FROM ($EDGES) WHERE caller = 'analytics-service'")"

echo "# $pass passed, $fail failed"
[ "$fail" -eq 0 ]
