#!/usr/bin/env bash
# labs/vector-ingest-sizing — run Vector at a fixed event rate into ClickHouse Cloud for N seconds, then print results.
# Usage: CH_HOST=... CH_USER=... CH_PASSWORD=... bin/run.sh <events-per-second> <seconds>
# The password reaches the container through its environment only; nothing is written to disk.
set -euo pipefail
RATE=${1:-10000}; SECS=${2:-900}
HERE=$(cd "$(dirname "$0")/.." && pwd)
CFG=$(mktemp -d)
trap 'docker rm -f vector-sizing >/dev/null 2>&1 || true; rm -rf "$CFG"' EXIT
sed "s/^\(    threshold:\) [0-9]*.*/\1 $RATE/" "$HERE/vector/vector.yaml" > "$CFG/vector.yaml"

ch() { clickhouse client --host "$CH_HOST" --secure --user "$CH_USER" --password "$CH_PASSWORD" "$@"; }
ch --multiquery < "$HERE/sql/01_schema.sql"
START=$(ch -q "SELECT now()")
echo "start $START (UTC), rate $RATE events/s, $SECS s"

docker run -d --name vector-sizing --memory 2g --cpus 4 \
  -e VECTOR_DANGEROUSLY_ALLOW_ENV_VAR_INTERPOLATION=true \
  -e CH_URL="https://$CH_HOST:8443" -e CH_USER -e CH_PASSWORD \
  -v "$CFG:/etc/vector:ro" timberio/vector:0.61.0-debian --config /etc/vector/vector.yaml >/dev/null
sleep "$SECS"
docker logs vector-sizing 2>&1 | grep -E "ERROR|WARN" | sort | uniq -c | sort -rn | head -5 || true
docker rm -f vector-sizing >/dev/null
sleep 15
END=$(ch -q "SELECT now()")
echo "end $END (UTC)"
sed -e "s/{START}/$START/g" -e "s/{END}/$END/g" "$HERE/sql/02_results.sql" | ch --multiquery --format PrettyCompactMonoBlock
