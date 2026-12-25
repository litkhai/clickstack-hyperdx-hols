#!/usr/bin/env bash
# Stop and remove the generator's containers. The telemetry stays in _base.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
docker compose --env-file ../../_base/.env down
