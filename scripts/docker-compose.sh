#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p tmp
task_override=$(mktemp tmp/compose-XXXXXX.yaml)
trap 'rm -f "$task_override"' EXIT
docker run --rm --entrypoint /app/.venv/bin/python \
  --mount "type=bind,src=$PWD/config,dst=/app/config,readonly" \
  energo-delo:local scripts/compose_config.py > "$task_override"
docker compose -f compose.yaml -f "$task_override" "$@"
