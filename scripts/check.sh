#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
uv run ruff check backend scripts
uv run pytest -q
(cd frontend && npm test && npm run build)
uv run python scripts/evaluate.py
