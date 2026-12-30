#!/usr/bin/env bash
# Remove the containers, the data and the local test user.
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
docker compose down -v
rm -f .env
