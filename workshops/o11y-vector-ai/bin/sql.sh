#!/usr/bin/env bash
# Run one query file against the ClickHouse in _base/.env and print a table.
#   bin/sql.sh queries/s1-service-map.sql
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
set -a; . "$here/../../_base/.env"; set +a
curl -sS --fail-with-body --user "$CH_USER:$CH_PASSWORD" \
    "$CH_URL/?database=$CH_DATABASE&default_format=PrettyCompactMonoBlock&output_format_pretty_color=0&output_format_pretty_row_numbers=0" \
    --data-binary @"$1"
