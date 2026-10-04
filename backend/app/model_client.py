"""Small transport for ProxyAPI, local inference and Yandex Completions."""

import time
from urllib.parse import urlsplit

import httpx

from app.config import Settings


class ModelError(Exception):
    """Public error code only: never retain provider bodies or credentials."""


class ModelClient:
    def __init__(self, config: Settings):
        self.config = config

    @property
    def configured(self) -> bool:
        cfg = self.config
        if cfg.model_provider == "local":
            return True
        local = urlsplit(cfg.model_base_url).hostname in {
            "localhost",
            "127.0.0.1",
            "::1",
            "host.docker.internal",
        }
        return bool(
            cfg.model_base_url
            and cfg.model_name
            and "YOUR_" not in cfg.model_name
            and "YOUR_" not in cfg.model_project
            and (local or cfg.model_api_key)
        )

    def headers(self) -> dict[str, str]:
        headers = {}
        if self.config.model_api_key:
            headers["Authorization"] = f"{self.config.model_auth_scheme} {self.config.model_api_key}"
        if self.config.model_project:
            headers["OpenAI-Project"] = self.config.model_project
        return headers

    def complete(self, messages: list[dict], schema: dict, *, probe: bool = False) -> tuple[str, dict]:
        cfg = self.config
        if not self.configured or cfg.model_provider == "local":
            raise ModelError("not_configured")
        payload = {
            "model": cfg.model_name,
            "max_tokens": 1024 if probe else cfg.model_max_tokens,
            "messages": messages,
            "response_format": {"type": "json_object"},
        }
        if cfg.model_response_format == "json_schema":
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "court_extraction", "strict": True, "schema": schema},
            }
        if cfg.model_temperature is not None:
            payload["temperature"] = cfg.model_temperature
        if cfg.model_reasoning_effort:
            payload["reasoning_effort"] = "low" if probe else cfg.model_reasoning_effort
        started = time.monotonic()
        # Retry only explicit temporary server rejections. A timeout may already
        # have consumed tokens; do not automatically repeat an uncertain request.
        try:
            with httpx.Client(timeout=cfg.model_timeout, follow_redirects=False) as client:
                for attempt in range(cfg.model_retries + 1):
                    response = client.post(
                        cfg.model_base_url.rstrip("/") + "/chat/completions",
                        json=payload,
                        headers=self.headers(),
                    )
                    if response.status_code in {429, 502, 503, 504} and attempt < cfg.model_retries:
                        time.sleep(min(2**attempt, 2))
                        continue
                    if response.is_error:
                        raise ModelError(f"http_{response.status_code}")
                    data = response.json()
                    choice = data["choices"][0]
                    if choice.get("finish_reason") not in {None, "stop"}:
                        raise ModelError("incomplete_response")
                    message = choice["message"]
                    if message.get("refusal") or not isinstance(message.get("content"), str):
                        raise ModelError("invalid_response")
                    usage = data.get("usage") or {}
                    counters = {
                        key: value
                        for key, value in usage.items()
                        if key in {"prompt_tokens", "completion_tokens", "total_tokens"}
                        and isinstance(value, int)
                        and value >= 0
                    }
                    return message["content"], {
                        "latency_ms": round((time.monotonic() - started) * 1000),
                        "attempts": attempt + 1,
                        "usage": counters,
                        "reported_model": data.get("model")
                        if data.get("model") in {cfg.model_name, cfg.model_name.rsplit("/", 1)[-1]}
                        else None,
                    }
        except httpx.TimeoutException:
            raise ModelError("timeout") from None
        except httpx.HTTPError:
            raise ModelError("network_error") from None
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise ModelError("invalid_response") from None
        raise ModelError("invalid_response")

    def list_models(self) -> list[str]:
        if not self.configured or self.config.model_provider == "local":
            raise ModelError("not_configured")
        try:
            with httpx.Client(timeout=self.config.model_timeout, follow_redirects=False) as client:
                response = client.get(
                    self.config.model_base_url.rstrip("/") + "/models",
                    headers=self.headers(),
                )
                if response.is_error:
                    raise ModelError(f"http_{response.status_code}")
                return sorted(item["id"] for item in response.json()["data"] if isinstance(item["id"], str))
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise ModelError("catalog_unavailable") from None

    def check(self) -> dict:
        """Explicit small, billable probe. No actual documents are sent."""
        if self.config.model_provider == "local":
            return {
                "status": "local",
                "available": True,
                "message": "Локальный профиль; API не используется.",
            }
        schema = {
            "type": "object",
            "properties": {"status": {"type": "string", "enum": ["ok"]}},
            "required": ["status"],
            "additionalProperties": False,
        }
        try:
            import json

            raw, metadata = self.complete(
                [{"role": "user", "content": 'Проверка JSON. Верни только {"status":"ok"}.'}],
                schema,
                probe=True,
            )
            if json.loads(raw) != {"status": "ok"}:
                raise ModelError("invalid_json")
            return {
                "status": "connected",
                "available": True,
                "message": "API и JSON-ответ проверены.",
                **metadata,
            }
        except (ModelError, ValueError) as error:
            code = str(error) if isinstance(error, ModelError) else "invalid_json"
            messages = {
                "not_configured": "Заполните токен и параметры выбранного профиля.",
                "http_401": "API отклонил авторизацию. Проверьте токен.",
                "http_403": "API запретил доступ. Проверьте разрешения ключа и доступ к модели.",
                "http_429": "API ограничил запросы. Проверьте лимиты и баланс.",
                "timeout": "Модель не ответила за установленное время.",
            }
            return {
                "status": "failed",
                "available": False,
                "code": code,
                "message": messages.get(code, "API недоступен или ответ не соответствует JSON-контракту."),
            }
