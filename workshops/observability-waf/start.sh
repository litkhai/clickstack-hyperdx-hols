#!/usr/bin/env bash
# Build and start the generator against the local _base/ stack. Start _base first and put
# HYPERDX_INGESTION_KEY in _base/.env (README, "Start"). Traffic begins with the page's
# Start Generation button, or: curl -X POST http://localhost:9873/api/start
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
env_file=../../_base/.env

[ -f "$env_file" ] || { echo "no _base/.env: cp _base/.env.example _base/.env first" >&2; exit 1; }
grep -q '^HYPERDX_INGESTION_KEY=.' "$env_file" || {
    echo "HYPERDX_INGESTION_KEY is empty in _base/.env" >&2
    echo "copy it from HyperDX: Team Settings -> API Keys -> Ingestion API Key" >&2
    exit 1
}

docker compose --env-file "$env_file" up -d --build
echo
echo "generator page: http://localhost:${WEB_UI_PORT:-9873}"
echo "HyperDX:        http://localhost:8080"
