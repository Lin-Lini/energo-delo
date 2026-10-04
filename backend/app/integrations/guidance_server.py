"""Local read-only guidance MCP. No model, registry, mail or secrets imports."""

import json
import re
from pathlib import Path
from typing import Annotated

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from app.integrations.contracts import GuidanceResult

server = MCPServer("ЭнергоДело: памятки", version="1.0")
DATA = Path(__file__).resolve().parents[3] / "data/knowledge/operator-guide.json"


@server.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False))
def search_guidance(query: Annotated[str, Field(min_length=1, max_length=1200)]) -> GuidanceResult:
    """Find internal demo operating guidance; not legal advice or external law."""
    terms = {s[:5] for s in re.findall(r"[а-яёa-z]{3,}", query.casefold())}
    records = json.loads(DATA.read_text())
    ranked = sorted(
        records,
        key=lambda r: sum(t in (r["title"] + " " + r["text"]).casefold() for t in terms),
        reverse=True,
    )
    return GuidanceResult(items=ranked[:3], kind="internal_demo_guidance", version="1.0")


if __name__ == "__main__":
    server.run()
