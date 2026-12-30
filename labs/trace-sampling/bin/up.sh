#!/usr/bin/env bash
# Start the stack and create the five trace tables. The collectors start once ClickStack is healthy.
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f .env ] || (umask 077; cp .env.example .env)
docker compose up -d --wait clickstack
docker exec -i sampling-clickstack clickhouse-client -n < sql/01-schema.sql
docker compose up -d
