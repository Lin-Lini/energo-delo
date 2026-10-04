import hmac
from urllib.parse import urlsplit

import httpx

from app.config import Settings
from app.privacy import MaskedContext, mask_texts
from app.runtime_keys import runtime_key


class PrivacyUnavailable(Exception):
    pass


def protect(texts: list[str], config: Settings, hints: list[str] | None = None) -> MaskedContext:
    if not config.privacy_url:
        try:
            return mask_texts(texts, hints)
        except ValueError:
            raise PrivacyUnavailable("privacy_invalid_input") from None
    url = urlsplit(config.privacy_url)
    if (
        url.scheme != "http"
        or url.hostname not in {"privacy", "127.0.0.1", "::1"}
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
        or url.path not in {"", "/"}
    ):
        raise PrivacyUnavailable("privacy_configuration")
    key = runtime_key(config.privacy_key_file.parent, "privacy")
    try:
        with httpx.Client(timeout=5, follow_redirects=False, trust_env=False) as client:
            response = client.post(
                config.privacy_url.rstrip("/") + "/v1/mask",
                json={"texts": texts, "hints": hints or []},
                headers={"Authorization": "Bearer " + key},
            )
            if response.is_error:
                raise PrivacyUnavailable("privacy_unavailable")
            data = response.json()
            result = MaskedContext(data["texts"], data["mapping"], data["version"], "service")
            if len(result.texts) != len(texts) or any(
                not hmac.compare_digest(result.restore(masked).encode(), raw.encode())
                for masked, raw in zip(result.texts, texts, strict=True)
            ):
                raise PrivacyUnavailable("privacy_invalid_response")
            return result
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise PrivacyUnavailable("privacy_unavailable") from None
