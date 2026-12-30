#!/usr/bin/env bash
# Remove the container and its data.
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
docker compose down -v
