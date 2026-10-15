"""Optional named API accounts; roles are server-owned, never request headers."""

import hashlib
import hmac
import re
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class Account(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["operator", "lawyer", "admin"]
    token: SecretStr = Field(min_length=24)


class AccessControl:
    def __init__(self, enabled: bool, path: Path | None):
        self.enabled = enabled
        self.accounts = {}
        if enabled:
            try:
                accounts = tomllib.loads(path.read_text())["users"]
                self.accounts = {name: Account.model_validate(value) for name, value in accounts.items()}
                if not self.accounts or not any(a.role == "admin" for a in self.accounts.values()):
                    raise ValueError
                tokens = [a.token.get_secret_value() for a in self.accounts.values()]
                if any(token.startswith("REPLACE_") or not token.strip() for token in tokens):
                    raise ValueError
                if len(tokens) != len(set(tokens)):
                    raise ValueError
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                raise ValueError("Проверьте отдельный TOML-файл пользователей и токенов доступа.") from None

    def identity(self, authorization):
        if not self.enabled:
            return ("local", "admin")
        token = authorization.removeprefix("Bearer ") if authorization.startswith("Bearer ") else ""
        digest = hashlib.sha256(token.encode()).digest()
        for name, account in self.accounts.items():
            expected = hashlib.sha256(account.token.get_secret_value().encode()).digest()
            if hmac.compare_digest(digest, expected):
                return name, account.role
        return None

    @staticmethod
    def permitted(role, method, path):
        if role == "admin" or method in ("GET", "HEAD"):
            return True
        if method == "POST" and re.fullmatch(r"/api/documents/[a-f0-9]{32}/source/(search|locate)", path):
            return True
        if path in ("/api/copilot/ask", "/api/deadlines/calculate"):
            return True
        if path.startswith("/api/recoveries"):
            return role in ("operator", "lawyer")
        if path.startswith("/api/legal-tasks/") and method == "PATCH":
            return role in ("lawyer", "operator")
        if path.startswith("/api/legal-bulk/"):
            return role == "operator"
        if role == "operator":
            return (
                path.startswith(("/api/batches", "/api/documents/"))
                or path in ("/api/outbox/send", "/api/legal-tasks", "/api/document-links")
                or path.startswith("/api/mail/jobs/")
            )
        return False
