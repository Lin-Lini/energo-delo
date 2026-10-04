FROM node:22-bookworm-slim AS frontend
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-rus tesseract-ocr-eng libgomp1 && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.8.22 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY backend/ backend/
COPY config/models.example.toml config/secrets.example.toml config/
COPY config/copilot.example.toml config/
COPY config/app.example.toml config/
COPY scripts/ scripts/
COPY data/raw/ data/raw/
COPY data/legal_acts/ data/legal_acts/
COPY data/legal_markers.txt data/legal_markers.txt
COPY data/knowledge/ data/knowledge/
COPY --from=frontend /ui/dist frontend/dist/
ENV PYTHONPATH=/app/backend \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    OMP_THREAD_LIMIT=1
EXPOSE 8765
HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=3 \
    CMD ["/app/.venv/bin/python", "-c", "import json, urllib.request; data = json.load(urllib.request.urlopen('http://127.0.0.1:8765/api/health', timeout=3)); assert data['status'] == 'ok' and data['ocr_available']"]
CMD ["/app/.venv/bin/python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8765"]
