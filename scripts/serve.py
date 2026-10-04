"""Start the local server using the same TOML as the Docker deployment."""

import uvicorn
from app.application_config import load_application

if __name__ == "__main__":
    config, _ = load_application()
    print(f"ЭнергоДело: http://127.0.0.1:{config.server.http_port} — остановка Ctrl+C")
    uvicorn.run("app.main:app", host="127.0.0.1", port=config.server.http_port)
