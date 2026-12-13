#!/usr/bin/env bash
# Remove the container and its volume (data, HyperDX user, sources, dashboards). .env keeps the old test user; delete it too.
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
docker compose down -v
rm -f .env
