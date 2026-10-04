"""MCP/A2A outputs are pseudonymized too; remote hosts never receive the map."""

from app.config import Settings
from app.privacy import PERSONAL_FIELDS
from app.privacy_client import protect


def protected_payload(payload: dict, config: Settings, extra_hints: list[str] | None = None) -> dict:
    strings, hints = [], list(extra_hints or [])
    indexes = {}

    def collect(value, sensitive=False):
        if isinstance(value, dict):
            return {
                key: collect(child, (sensitive and key == "value") or key in PERSONAL_FIELDS)
                for key, child in value.items()
            }
        if isinstance(value, list):
            return [collect(child, sensitive) for child in value]
        if isinstance(value, str) or (
            sensitive and isinstance(value, (int, float)) and not isinstance(value, bool)
        ):
            text = str(value)
            if text not in indexes:
                indexes[text] = len(strings)
                strings.append(text)
            index = indexes[text]
            if sensitive:
                hints.append(text)
            return (index,)
        return value

    skeleton = collect(payload)
    masked = protect(strings or [""], config, hints)

    def reconstruct(value):
        if isinstance(value, tuple):
            return masked.texts[value[0]]
        if isinstance(value, dict):
            return {k: reconstruct(v) for k, v in value.items()}
        if isinstance(value, list):
            return [reconstruct(v) for v in value]
        return value

    return reconstruct(skeleton) | {"data_boundary": "pseudonymized", "privacy_version": masked.version}
