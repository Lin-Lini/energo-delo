"""Allowlisted MCP calls. Tool descriptions never become model instructions."""

import hashlib
import json
import sys

import anyio
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from app.config import ROOT
from app.integrations.config import Connector
from app.integrations.contracts import FinanceResult, GuidanceResult


async def call_connector(config: Connector, tool: str, arguments: dict) -> tuple[dict | None, dict]:
    trace = {"connector": config.builtin, "tool": tool, "status": "disabled"}
    if not config.enabled:
        return None, trace
    if tool not in config.allowed_tools:
        raise ValueError("Tool is outside connector capabilities")
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", f"app.integrations.{config.builtin}_server"],
        cwd=ROOT,
        env={"PYTHONPATH": str(ROOT / "backend")},
    )
    try:
        with anyio.fail_after(config.timeout_seconds):
            async with Client(parameters, read_timeout_seconds=config.timeout_seconds) as client:
                manifest = await client.list_tools()
                advertised = {t.name: t for t in manifest.tools}
                if tool not in advertised:
                    raise ValueError("Missing configured tool")
                trace["schema_sha256"] = hashlib.sha256(
                    json.dumps(advertised[tool].input_schema, sort_keys=True).encode()
                ).hexdigest()
                response = await client.call_tool(tool, arguments)
                data = response.structured_content
                if response.is_error or not isinstance(data, dict) or len(json.dumps(data)) > 12000:
                    raise ValueError("Invalid connector result")
                contract = GuidanceResult if config.builtin == "guidance" else FinanceResult
                data = contract.model_validate(data).model_dump()
                trace["status"] = "completed"
                return data, trace
    except Exception:
        # No raw tool errors, exception groups, environment or subprocess text.
        trace["status"] = "unavailable"
        return None, trace
