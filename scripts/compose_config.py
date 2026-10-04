"""Generate only the Docker host-port override from TOML, never credentials."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.application_config import load_application  # noqa: E402

config, _ = load_application()
if config.server.runtime_dir != "data/runtime" or config.server.cache_dir != "data/cache":
    raise SystemExit(
        "Docker использует data/runtime и data/cache: другие каталоги требуют изменения volumes."
    )
print("services:\n  energo-delo:\n    ports: !override")
print(f'      - "127.0.0.1:{config.server.http_port}:8765"')
