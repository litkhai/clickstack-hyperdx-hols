#!/usr/bin/env bash
# labs/vector-fanout-scaling — send a log stream from N small senders for S seconds, then print results.
# Usage: CH_HOST=... CH_USER=... CH_PASSWORD=... [CLUSTER=default] bin/run_ingest.sh <rows-per-s> <senders> <seconds> [async 0|1]
# Local: CH_URL=http://localhost:18123 CH_USER=default CH_PASSWORD= CLUSTER=local bin/run_ingest.sh 200 5 60 1
# CLUSTER=local reads the plain system tables (single node); any other value reads them through clusterAllReplicas.
# Credentials come from the environment only; nothing is written to disk or printed.
set -euo pipefail
RATE=${1:?rows-per-s}; SENDERS=${2:?senders}; SECS=${3:?seconds}; ASYNC=${4:-1}
HERE=$(cd "$(dirname "$0")/.." && pwd)
CLUSTER=${CLUSTER:-default}
RUN=${RUN:-$(date -u +%Y%m%dT%H%M%S)}
ch() { python3 "$HERE/bin/ch.py" "$@"; }

if [ "$CLUSTER" = local ]; then
  QL=system.query_log; PL=system.part_log
else
  QL="clusterAllReplicas('$CLUSTER', system.query_log)"; PL="clusterAllReplicas('$CLUSTER', system.part_log)"
fi

ch "$HERE/sql/01_schema.sql" >/dev/null
START=$(ch --format TSVRaw -q "SELECT now()")
echo "start $START (UTC), run $RUN, $RATE rows/s, $SENDERS senders, async_insert=$ASYNC, $SECS s"
python3 "$HERE/bin/fanout.py" --rows-per-s "$RATE" --senders "$SENDERS" --seconds "$SECS" --async "$ASYNC" --run-id "$RUN" || true
sleep 15
ch --keep-going -q "SYSTEM FLUSH LOGS" >/dev/null 2>&1 || true
END=$(ch --format TSVRaw -q "SELECT now()")
echo "end $END (UTC)"
ch --sub START="$START" --sub END="$END" --sub RUN="$RUN" --sub QUERY_LOG="$QL" --sub PART_LOG="$PL" "$HERE/sql/02_ingest_results.sql"
