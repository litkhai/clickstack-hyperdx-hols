#!/bin/bash
# Laptop check against a ClickHouse Cloud service: Vector 0.44.0 in Docker, the
# lab's transforms, database qp_lab. Prints every result; drops qp_lab at the end
# unless KEEP=1 (to register the ClickStack source on it first).
#
#   LAB_ENV=<env file with CH_HOST, CH_USER, CH_PASSWORD> cloud-check/check.sh
#
#   1. qp_lab.kong_access and qp_lab.app_logs from sql/schema.sql
#   2. run A, old config: pod_ch_rows before the header filter (credentials stored)
#   3. ALTER TABLE ... ADD COLUMN QueryParams
#   4. run B, new config: header filter + the service's header, QueryParams
#   5. sql/strip-headers.sql with the service's header added, on qp_lab
#   6. counts and rows before/after, mutation status
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); lab=$(dirname "$here")
: "${LAB_ENV:?path to an env file with CH_HOST, CH_USER, CH_PASSWORD}"
set -a; . "$LAB_ENV"; set +a
export CH_ENDPOINT="https://$CH_HOST:8443"
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
IMAGE=timberio/vector:0.44.0-debian
HDR=x-service-credential

ch() { clickhouse client --secure --host "$CH_HOST" --user "$CH_USER" --password "$CH_PASSWORD" "$@" 2> >(grep -v azure_validate >&2); }
q() { echo "-- $1"; ch --multiquery -q "$1"; }

vector_run() {   # mode run
  python3 "$here/build.py" "$1" "$work/$1.yaml" >/dev/null
  mkdir -p "$work/in-$2"; python3 "$here/gen.py" "$2" "$work/in-$2" >/dev/null
  echo "## run $2 ($1 config), $(date -u +%H:%M:%S) UTC"
  timeout -s INT 25 docker run --rm -v "$work:/cfg:ro" -v "$work/in-$2:/data:ro" --tmpfs /tmp/vdata \
    --env-file "$work/$1.yaml.env" -e CH_ENDPOINT -e CH_USER -e CH_PASSWORD "$IMAGE" --config "/cfg/$1.yaml" 2>&1 \
    | grep -E "ERROR|Vector has (started|stopped)" | cut -c1-200 || true
}

cred="positionCaseInsensitive(Body, '$HDR') > 0 OR arrayExists(v -> positionCaseInsensitive(v, '$HDR') > 0, mapValues(LogAttributes))"
secret="positionCaseInsensitive(Body, 'SECRET') > 0 OR arrayExists(v -> positionCaseInsensitive(v, 'SECRET') > 0, mapValues(LogAttributes))"

echo "## schema"
sed 's/DATABASE IF NOT EXISTS logs;/DATABASE IF NOT EXISTS qp_lab;/; s/EXISTS logs\./EXISTS qp_lab./' "$lab/sql/schema.sql" > "$work/schema.sql"
ch --multiquery --queries-file "$work/schema.sql"
q "SELECT version()"

vector_run old A
q "SELECT LogAttributes['run'] AS run, countIf($cred) AS with_header, countIf($secret) AS with_secret, count() AS rows FROM qp_lab.app_logs GROUP BY run ORDER BY run FORMAT TSVWithNames"

echo "## add QueryParams"
q "ALTER TABLE qp_lab.kong_access ADD COLUMN IF NOT EXISTS QueryParams Map(LowCardinality(String), String) CODEC(ZSTD(1))"

vector_run new B
q "SELECT UserAgent, Gateway, Api, Path, QueryParams FROM qp_lab.kong_access ORDER BY UserAgent, Gateway, Api FORMAT TSVWithNames"
q "SELECT LogAttributes['run'] AS run, countIf($cred) AS with_header, countIf($secret) AS with_secret, count() AS rows FROM qp_lab.app_logs GROUP BY run ORDER BY run FORMAT TSVWithNames"

echo "## cleanup (sql/strip-headers.sql + $HDR, on qp_lab)"
sed "s/(?i:authorization/(?i:$HDR|authorization/g; s/logs\.app_logs/qp_lab.app_logs/g" "$lab/sql/strip-headers.sql" > "$work/strip.sql"
ch --multiquery --queries-file "$work/strip.sql"
echo "strip-headers.sql finished, $(date -u +%H:%M:%S) UTC"
q "SELECT 'after' AS step, countIf($cred) AS with_header, countIf($secret) AS with_secret, count() AS rows FROM qp_lab.app_logs FORMAT TSVWithNames"
q "SELECT LogAttributes['run'] AS run, Format, Body, isValidJSON(Body) AS body_is_json, LogAttributes, arrayAll(v -> NOT startsWith(v, '{') OR isValidJSON(v), mapValues(LogAttributes)) AS attrs_ok FROM qp_lab.app_logs ORDER BY run, Body FORMAT TSVWithNames"
q "SELECT is_done, latest_fail_reason, substring(command, 1, 60) AS command FROM system.mutations WHERE database = 'qp_lab' ORDER BY create_time FORMAT TSVWithNames"

if [ "${KEEP:-0}" = 1 ]; then echo "## kept qp_lab (drop with: DROP DATABASE qp_lab SYNC)"; else
  q "DROP DATABASE qp_lab SYNC"; fi
