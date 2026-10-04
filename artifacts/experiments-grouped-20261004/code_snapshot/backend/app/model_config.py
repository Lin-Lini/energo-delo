"""Versioned model profiles. Credentials are read separately and never serialized."""

import tomllib
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator


class ModelProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["local", "openai-compatible", "yandex"]
    model: str = Field(min_length=1)
    base_url: str = ""
    secret: str = ""
    project: str = ""
    auth_scheme: Literal["Bearer", "Api-Key"] = "Bearer"
    timeout_seconds: float = Field(default=90, ge=1, le=300)
    max_context_chars: int = Field(default=90000, ge=1000, le=400000)
    max_output_tokens: int = Field(default=16000, ge=128, le=64000)
    response_format: Literal["json_object", "json_schema"] = "json_object"
    reasoning_effort: Literal["low", "medium", "high"] | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    retries: int = Field(default=1, ge=0, le=2)
    prompt_variant: Literal["generic", "qwen"] = "generic"

    @field_validator("base_url")
    @classmethod
    def valid_url(cls, value: str) -> str:
        if not value:
            return value
        url = urlsplit(value)
        local = url.hostname in {"localhost", "127.0.0.1", "::1", "host.docker.internal"}
        if (
            not url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
            or (url.scheme != "https" and not (url.scheme == "http" and local))
        ):
            raise ValueError("Нужен HTTPS base_url без ключей; HTTP допустим для localhost.")
        return value.rstrip("/")

    @model_validator(mode="after")
    def remote_url(self):
        if self.provider != "local" and not self.base_url:
            raise ValueError("Для API-профиля требуется base_url.")
        return self


class ModelRegistry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1]
    active_profile: str
    secrets_file: str = "secrets.local.toml"
    profiles: dict[str, ModelProfile]

    @model_validator(mode="after")
    def active_exists(self):
        if self.active_profile not in self.profiles:
            raise ValueError("active_profile отсутствует в profiles.")
        return self


def load_models(path: Path, profile: str | None = None) -> tuple[str, ModelProfile, SecretStr]:
    """Fail explicitly on malformed configuration, without echoing input or credentials."""
    try:
        registry = ModelRegistry.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        raise ValueError("Не удалось прочитать конфигурацию моделей: проверьте TOML и схему.") from None
    name = profile or registry.active_profile
    if name not in registry.profiles:
        raise ValueError("Запрошенный профиль модели отсутствует в конфигурации.")
    selected = registry.profiles[name]
    key = SecretStr("")
    if selected.provider != "local" and selected.secret:
        secret_path = path.parent / registry.secrets_file
        if secret_path.exists():
            try:
                data = tomllib.loads(secret_path.read_text(encoding="utf-8"))
                token = data.get("tokens", {}).get(selected.secret, "")
                if not isinstance(token, str):
                    raise ValueError
                key = SecretStr(token.strip())
            except (OSError, ValueError, AttributeError):
                raise ValueError("Не удалось прочитать файл токенов: проверьте его TOML-структуру.") from None
    return name, selected, key
