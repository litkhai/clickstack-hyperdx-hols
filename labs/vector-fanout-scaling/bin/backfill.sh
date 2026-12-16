#!/usr/bin/env bash
# labs/vector-fanout-scaling — fill fanout_hist with <days> days of sample logs, server side, one INSERT per day and table.
# Usage: CH_HOST=... CH_USER=... CH_PASSWORD=... bin/backfill.sh <days> [rows-per-day] [app-share]
#   rows-per-day defaults to 95000000 (1x), app-share to 0.06. Credentials from env only (CH_URL for local http).
# Resumable: a slice already holding its full row count is skipped; a partial slice (stopped mid-INSERT) is deleted and
# redone. To resume after a stop, set ANCHOR to the value the first run printed (unix seconds), else the slices move.
set -euo pipefail
DAYS=${1:?days}; PER_DAY=${2:-95000000}; SHARE=${3:-0.06}
HERE=$(cd "$(dirname "$0")/.." && pwd)
ch() { python3 "$HERE/bin/ch.py" "$@"; }
ANCHOR=${ANCHOR:-$(( $(date -u +%s) / 3600 * 3600 ))}
APP=$(python3 -c "print(round($PER_DAY * $SHARE))"); ACC=$(( PER_DAY - APP ))
echo "anchor $ANCHOR, $DAYS days, $ACC access + $APP app rows per day (re-run with ANCHOR=$ANCHOR to resume)"
ch "$HERE/sql/01_schema.sql" >/dev/null
ch --section schema "$HERE/sql/03_backfill.sql" >/dev/null
for ((d = 0; d < DAYS; d++)); do
  TO=$(( ANCHOR - d * 86400 )); FROM=$(( TO - 86400 ))
  subs=(--sub ANCHOR=$ANCHOR --sub DAY=$d --sub FROM=$FROM --sub TO=$TO --sub ACCESS_ROWS=$ACC --sub APP_ROWS=$APP)
  have=$(ch --format TSV --section count "${subs[@]}" "$HERE/sql/03_backfill.sql")
  if [ "$have" = "$(printf '%s\t%s' "$ACC" "$APP")" ]; then echo "day $d: done already, skipped"; continue; fi
  [ "$have" = "$(printf '0\t0')" ] || { echo "day $d: partial ($have), deleting"; ch --section clear "${subs[@]}" "$HERE/sql/03_backfill.sql"; }
  t0=$(date +%s)
  ch --section access "${subs[@]}" "$HERE/sql/03_backfill.sql"
  ch --section app "${subs[@]}" "$HERE/sql/03_backfill.sql"
  echo "day $d: $ACC + $APP rows in $(( $(date +%s) - t0 )) s"
done
ch --format PrettyCompactMonoBlock -q "SELECT table, sum(rows) AS stored_rows, formatReadableSize(sum(data_compressed_bytes)) AS compressed, round(sum(data_compressed_bytes) / sum(rows), 1) AS bytes_per_row, count() AS parts FROM system.parts WHERE database = 'fanout_hist' AND active GROUP BY table ORDER BY table"
