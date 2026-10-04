"""Isolated masking service: no models, document store, SMTP or connector imports."""

import hmac
import os
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.json_limits import JsonBodyLimit
from app.privacy import mask_texts

app = FastAPI(title="ЭнергоДело: privacy", docs_url=None, redoc_url=None)
app.add_middleware(JsonBodyLimit, paths=("/v1/mask",), max_bytes=8 * 1024 * 1024, concurrent=2)
container = Path("/.dockerenv").exists()
key_file = Path("/run/privacy.token") if container else Path("data/runtime/keys/privacy.token")
SERVICE_KEY = key_file.read_text().strip() if key_file.exists() else ""
if container:
    os.setgroups([])
    os.setgid(10001)
    os.setuid(10001)


class MaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    texts: list[str] = Field(min_length=1, max_length=401)
    hints: list[str] = Field(default_factory=list, max_length=200)


@app.get("/health")
def health():
    if not SERVICE_KEY:
        raise HTTPException(503, "Service key missing")
    return {"status": "ok"}


@app.post("/v1/mask")
def mask(payload: MaskRequest, authorization: str = Header(default="")):
    if not SERVICE_KEY or not hmac.compare_digest(authorization.encode(), ("Bearer " + SERVICE_KEY).encode()):
        raise HTTPException(401, "Service authorization required")
    if sum(len(t) for t in payload.texts) > 2_000_000 or sum(len(t) for t in payload.hints) > 30000:
        raise HTTPException(413, "Context limit exceeded")
    try:
        result = mask_texts(payload.texts, payload.hints)
    except ValueError:
        raise HTTPException(422, "Reserved placeholder in input") from None
    return {"texts": result.texts, "mapping": result.mapping, "version": result.version}
