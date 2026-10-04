"""Application and mail settings, separate from model profiles and credentials."""

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ServerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    http_port: int = Field(default=8765, ge=1, le=65535)
    worker_processes: int = Field(default=2, ge=1, le=4)
    max_file_bytes: int = Field(default=30 * 1024 * 1024, ge=1)
    runtime_dir: str = "data/runtime"
    cache_dir: str = "data/cache"


class MailConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["local", "smtp"] = "local"
    recipient: str = "lawyer@demo.local"
    sender: str = "assistant@demo.local"
    auto_send: bool = True
    host: str = "127.0.0.1"
    port: int = Field(default=1025, ge=1, le=65535)
    starttls: bool = False
    tls: bool = False
    username: str = ""
    password_file: str = ""
    timeout_seconds: float = Field(default=15, gt=0, le=120)
    max_attempts: int = Field(default=3, ge=1, le=10)
    retry_delay_seconds: int = Field(default=60, ge=1, le=3600)


class AccessConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    users_file: str = "users.local.toml"


class ApplicationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1]
    server: ServerConfig = Field(default_factory=ServerConfig)
    mail: MailConfig = Field(default_factory=MailConfig)
    access: AccessConfig = Field(default_factory=AccessConfig)


def load_application(path: Path | None = None) -> tuple[ApplicationConfig, Path]:
    directory = Path(__file__).resolve().parents[2] / "config"
    path = path or (
        directory / "app.local.toml"
        if (directory / "app.local.toml").exists()
        else directory / "app.example.toml"
    )
    try:
        config = ApplicationConfig.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        raise ValueError("Не удалось прочитать настройки приложения: проверьте TOML и схему.") from None
    return config, path.resolve()
