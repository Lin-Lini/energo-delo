#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
docker build -t energo-delo:local .
mkdir -p data/runtime/keys
bash scripts/docker-compose.sh run --rm --no-deps -T --user "$(id -u):$(id -g)" --entrypoint /app/.venv/bin/python energo-delo scripts/init_runtime_keys.py
bash scripts/docker-compose.sh up -d --no-build --wait --wait-timeout 180
