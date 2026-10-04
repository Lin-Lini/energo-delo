from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.model_config import load_models

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ENERGO_", env_file=ROOT / ".env", extra="ignore")

    runtime_dir: Path = ROOT / "data/runtime"
    cache_dir: Path = ROOT / "data/cache"
    model_provider: Literal["local", "openai-compatible", "yandex"] = "local"
    model_name: str = "local-rules"
    model_base_url: str = "http://localhost:11434/v1"
    model_api_key: str = Field(default="", repr=False, exclude=True)
    model_timeout: float = 40
    model_max_chars: int = 24000
    model_profile: str = "local"
    model_project: str = ""
    model_auth_scheme: str = "Bearer"
    model_max_tokens: int = 3000
    model_response_format: Literal["json_object", "json_schema"] = "json_object"
    model_reasoning_effort: str | None = None
    model_temperature: float | None = 0
    model_retries: int = 1
    model_prompt_variant: Literal["generic", "qwen"] = "generic"
    mail_mode: Literal["local", "smtp"] = "local"
    mail_to: str = "lawyer@demo.local"
    mail_from: str = "assistant@demo.local"
    smtp_host: str = "127.0.0.1"
    smtp_port: int = 1025
    smtp_user: str = ""
    smtp_password: str = Field(default="", repr=False, exclude=True)
    smtp_starttls: bool = False
    auto_mail: bool = True
    max_file_bytes: int = 30 * 1024 * 1024
    worker_processes: int = Field(default=2, ge=1, le=4)
    public_base_url: str = Field(
        default="http://127.0.0.1:8765", pattern=r"^http://(127\.0\.0\.1|\[::1\]):[0-9]{1,5}$"
    )
    privacy_url: str = ""
    privacy_key_file: Path = ROOT / "data/runtime/keys/privacy.token"

    @classmethod
    def from_model_config(cls, path: Path | None = None, profile: str | None = None, **overrides):
        directory = ROOT / "config"
        path = path or (
            directory / "models.local.toml"
            if (directory / "models.local.toml").exists()
            else directory / "models.example.toml"
        )
        name, selected, key = load_models(path, profile)
        values = {
            "model_profile": name,
            "model_provider": selected.provider,
            "model_name": selected.model,
            "model_base_url": selected.base_url,
            "model_api_key": key.get_secret_value(),
            "model_project": selected.project,
            "model_auth_scheme": selected.auth_scheme,
            "model_timeout": selected.timeout_seconds,
            "model_max_chars": selected.max_context_chars,
            "model_max_tokens": selected.max_output_tokens,
            "model_response_format": selected.response_format,
            "model_reasoning_effort": selected.reasoning_effort,
            "model_temperature": selected.temperature,
            "model_retries": selected.retries,
            "model_prompt_variant": selected.prompt_variant,
        }
        return cls(**(values | overrides))


settings = Settings.from_model_config()
