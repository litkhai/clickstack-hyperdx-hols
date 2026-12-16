#!/usr/bin/env bash
# labs/vector-fanout-scaling — run the five read queries on fanout_hist over time windows, cold then warm, then print what they cost.
# Usage: CH_HOST=... CH_USER=... CH_PASSWORD=... [CLUSTER=default] bin/run_queries.sh <window...>   (1h 24h 7d 30d)
# Local: CH_URL=http://localhost:18123 CH_USER=default CH_PASSWORD= CLUSTER=local bin/run_queries.sh 1h 24h
# Pass 1 follows SYSTEM DROP FILESYSTEM CACHE and SYSTEM DROP MARK CACHE (if either is refused, that is printed and
# pass 1 is only the first run); passes 2 and 3 are warm. Credentials from the environment only.
set -euo pipefail
[ $# -ge 1 ] || { echo "usage: $0 <window...> (1h 24h 7d 30d)" >&2; exit 2; }
HERE=$(cd "$(dirname "$0")/.." && pwd)
CLUSTER=${CLUSTER:-default}
ch() { python3 "$HERE/bin/ch.py" "$@"; }
if [ "$CLUSTER" = local ]; then QL=system.query_log; else QL="clusterAllReplicas('$CLUSTER', system.query_log)"; fi
START=$(ch --format TSVRaw -q "SELECT now()")
for W in "$@"; do
  case $W in
    1h) INT="1 HOUR"; SECS=3600;; 24h) INT="24 HOUR"; SECS=86400;;
    7d) INT="7 DAY"; SECS=604800;; 30d) INT="30 DAY"; SECS=2592000;;
    *) echo "unknown window $W" >&2; exit 2;;
  esac
  for Q in q1 q2 q3 q4 q5; do
    for PASS in 1 2 3; do
      if [ "$PASS" = 1 ]; then
        for D in "SYSTEM DROP FILESYSTEM CACHE" "SYSTEM DROP MARK CACHE"; do
          ch -q "$D" >/dev/null 2>"${TMPDIR:-/tmp}/dropcache.$$" || echo "$Q $W: '$D' refused: $(head -c 160 "${TMPDIR:-/tmp}/dropcache.$$"); pass 1 is first-run only"
        done
      fi
      ch --format Null --setting use_query_cache=0 --setting "log_comment=q:$Q:$W:$PASS" \
        --sub WINDOW="$INT" --sub BUCKET=$(( SECS / 60 )) --section $Q "$HERE/sql/04_queries.sql"
    done
  done
done
rm -f "${TMPDIR:-/tmp}/dropcache.$$"
sleep 8
ch --keep-going -q "SYSTEM FLUSH LOGS" >/dev/null 2>&1 || true
ch --sub START="$START" --sub QUERY_LOG="$QL" --section report "$HERE/sql/04_queries.sql"
