from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.application_config import load_application
from app.model_config import load_models

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseModel):
    model_config = ConfigDict(extra="ignore")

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
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    smtp_user: str = ""
    smtp_password: str = Field(default="", repr=False, exclude=True)
    smtp_password_file: Path | None = Field(default=None, repr=False, exclude=True)
    smtp_starttls: bool = False
    smtp_tls: bool = False
    smtp_timeout: float = Field(default=15, gt=0, le=120)
    auto_mail: bool = True
    mail_max_attempts: int = Field(default=3, ge=1, le=10)
    mail_retry_delay_seconds: int = Field(default=60, ge=1, le=3600)
    access_enabled: bool = False
    access_users_file: Path | None = Field(default=None, repr=False, exclude=True)
    max_file_bytes: int = 30 * 1024 * 1024
    worker_processes: int = Field(default=2, ge=1, le=4)
    public_base_url: str = Field(
        default="http://127.0.0.1:8765", pattern=r"^http://(127\.0\.0\.1|\[::1\]):[0-9]{1,5}$"
    )
    privacy_url: str = ""
    privacy_key_file: Path = ROOT / "data/runtime/keys/privacy.token"

    @classmethod
    def from_model_config(
        cls,
        path: Path | None = None,
        profile: str | None = None,
        *,
        app_path: Path | None = None,
        **overrides,
    ):
        application, application_path = load_application(app_path)
        directory = ROOT / "config"
        path = path or (
            directory / "models.local.toml"
            if (directory / "models.local.toml").exists()
            else directory / "models.example.toml"
        )
        name, selected, key = load_models(path, profile)
        values = {
            "runtime_dir": ROOT / application.server.runtime_dir,
            "cache_dir": ROOT / application.server.cache_dir,
            "worker_processes": application.server.worker_processes,
            "max_file_bytes": application.server.max_file_bytes,
            "public_base_url": f"http://127.0.0.1:{application.server.http_port}",
            "privacy_url": "http://privacy:8787" if Path("/.dockerenv").exists() else "",
            "mail_mode": application.mail.mode,
            "mail_to": application.mail.recipient,
            "mail_from": application.mail.sender,
            "auto_mail": application.mail.auto_send,
            "mail_max_attempts": application.mail.max_attempts,
            "mail_retry_delay_seconds": application.mail.retry_delay_seconds,
            "access_enabled": application.access.enabled,
            "access_users_file": application_path.parent / application.access.users_file,
            "smtp_host": application.mail.host,
            "smtp_port": application.mail.port,
            "smtp_starttls": application.mail.starttls,
            "smtp_tls": application.mail.tls,
            "smtp_user": application.mail.username,
            "smtp_password_file": (
                application_path.parent / application.mail.password_file
                if application.mail.password_file
                else None
            ),
            "smtp_timeout": application.mail.timeout_seconds,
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
        values.update(overrides)
        if "privacy_key_file" not in overrides:
            values["privacy_key_file"] = Path(values["runtime_dir"]) / "keys/privacy.token"
        return cls(**values)


settings = Settings.from_model_config()
