from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ENERGO_", env_file=ROOT / ".env", extra="ignore")

    runtime_dir: Path = ROOT / "data/runtime"
    cache_dir: Path = ROOT / "data/cache"
    model_provider: Literal["local", "openai-compatible", "yandex"] = "local"
    model_name: str = "local-rules"
    model_base_url: str = "http://localhost:11434/v1"
    model_api_key: str = ""
    model_timeout: float = 40
    model_max_chars: int = 24000
    mail_mode: Literal["local", "smtp"] = "local"
    mail_to: str = "lawyer@demo.local"
    mail_from: str = "assistant@demo.local"
    smtp_host: str = "127.0.0.1"
    smtp_port: int = 1025
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = False
    auto_mail: bool = True
    max_file_bytes: int = 30 * 1024 * 1024


settings = Settings()
