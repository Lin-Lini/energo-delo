#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if ! command -v uv >/dev/null; then
  echo 'Установите uv: https://docs.astral.sh/uv/getting-started/installation/'
  exit 1
fi
if ! command -v tesseract >/dev/null; then
  echo 'Нужен Tesseract: macOS — brew install tesseract tesseract-lang; Linux — apt install tesseract-ocr tesseract-ocr-rus'
  exit 1
fi
if ! tesseract --list-langs 2>/dev/null | grep -qx rus; then
  echo 'Установите русскую языковую модель Tesseract (rus).'
  exit 1
fi
uv sync --frozen
(cd frontend && npm ci --no-audit --no-fund && npm run build)
PYTHONPATH=backend exec .venv/bin/python scripts/serve.py
