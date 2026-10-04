import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.config import ROOT


class Connector(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    builtin: Literal["guidance", "finance"]
    allowed_tools: list[str]
    timeout_seconds: float = Field(default=5, ge=1, le=15)

    @model_validator(mode="after")
    def restrict_tools(self):
        allowed = {"guidance": {"search_guidance"}, "finance": {"check_amounts"}}[self.builtin]
        if set(self.allowed_tools) != allowed:
            raise ValueError("Connector capability mismatch")
        return self


class CopilotConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    enabled: bool = True
    max_documents: int = Field(default=3, ge=1, le=3)
    max_context_chars: int = Field(default=18000, ge=2000, le=30000)
    max_output_tokens: int = Field(default=8192, ge=512, le=16000)
    timeout_seconds: float = Field(default=90, ge=5, le=120)
    max_concurrent_requests: int = Field(default=2, ge=1, le=4)
    allow_delegated_model_calls: bool = False
    connectors: dict[str, Connector] = Field(default_factory=dict)


def load_copilot(path: Path | None = None) -> CopilotConfig:
    path = path or ROOT / "config/copilot.local.toml"
    if not path.exists():
        path = ROOT / "config/copilot.example.toml"
    return CopilotConfig.model_validate(tomllib.loads(path.read_text()))
