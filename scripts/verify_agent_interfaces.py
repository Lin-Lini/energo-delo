"""Read-only live protocol probes. --allow-api opts into exactly one paid copilot call."""

import argparse
import asyncio
import json
import sys
import uuid
from pathlib import Path

import httpx
from mcp import Client
from mcp.client.stdio import StdioServerParameters

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def content(result):
    assert not result.is_error
    if result.structured_content is not None:
        return result.structured_content
    return json.loads(next(c.text for c in result.content if c.type == "text"))


async def probe(args):
    with httpx.Client(base_url=args.base_url, timeout=130, trust_env=False) as client:
        client.get("/api/health").raise_for_status()
        listing = client.get("/api/documents?page=1&page_size=100").json()
        doc = next(
            d
            for d in listing["items"]
            if d["status"] not in {"queued", "processing", "error"} and d["document_type"] == "court_order"
        )
        before = client.get("/api/documents/" + doc["id"]).json()
        key = (ROOT / "data/runtime/keys/delegation.token").read_text().strip()
        card = client.get("/.well-known/agent-card.json").json()
        task = {
            "jsonrpc": "2.0",
            "id": uuid.uuid4().hex,
            "method": "SendMessage",
            "params": {
                "message": {
                    "messageId": uuid.uuid4().hex,
                    "role": "ROLE_USER",
                    "parts": [
                        {
                            "text": json.dumps(
                                {
                                    "question": "Откуда сумма и что проверить?",
                                    "document_ids": [doc["id"]],
                                    "use_model": False,
                                },
                                ensure_ascii=False,
                            )
                        }
                    ],
                }
            },
        }
        assert client.post("/a2a", json=task).status_code == 401
        response = client.post(
            "/a2a", json=task, headers={"Authorization": "Bearer " + key, "A2A-Version": "1.0"}
        )
        response.raise_for_status()
        data = response.json()
        assert "result" in data and "error" not in data
        a2a_data = data["result"]["message"]["parts"][0]["data"]
        assert a2a_data["data_boundary"] == "pseudonymized" and "mapping" not in a2a_data
        report = {
            "a2a": {
                "protocol": card["supportedInterfaces"][0]["protocolVersion"],
                "unauthorized_rejected": True,
                "message_received": True,
                "output_pseudonymized": True,
            }
        }
        parameters = StdioServerParameters(
            command="docker",
            args=[
                "compose",
                "--project-directory",
                str(ROOT),
                "exec",
                "-T",
                "energo-delo",
                "/app/.venv/bin/python",
                "-m",
                "app.integrations.product_server",
            ],
        )
        async with Client(parameters, read_timeout_seconds=70) as mcp:
            tools = await mcp.list_tools()
            names = {t.name for t in tools.tools}
            assert names == {
                "search_documents",
                "get_document",
                "get_workflow_trace",
                "explain_field",
                "ask_copilot",
            }
            result = content(await mcp.call_tool("get_document", {"document_id": doc["id"]}))
            assert result["revision"] == before["revision"] and result["data_boundary"] == "pseudonymized"
            for key, field in before["result"]["fields"].items():
                assert result["fields"][key]["status"] == field["status"]
            answer = content(
                await mcp.call_tool(
                    "ask_copilot", {"question": "Что проверить?", "document_ids": [doc["id"]]}
                )
            )
            assert answer["mode"] == "local" and answer["data_boundary"] == "pseudonymized"
            resources = await mcp.list_resources()
            prompts = await mcp.list_prompts()
            assert resources.resources and prompts.prompts
            report["mcp"] = {
                "transport": "stdio",
                "tools": sorted(names),
                "resources": len(resources.resources),
                "prompts": len(prompts.prompts),
                "output_pseudonymized": True,
            }
        if args.allow_api:
            call = client.post(
                "/api/copilot/ask",
                json={
                    "question": "Откуда сумма? Раздели запись реестра и цитату документа. Что требует проверки?",
                    "document_ids": [doc["id"]],
                    "use_model": True,
                },
            )
            call.raise_for_status()
            answer = call.json()
            report["model"] = {
                "mode": answer["mode"],
                "metadata": answer["model_run"],
                "citations": len(answer["citations"]),
                "context_limited": answer["context_limited"],
            }
            assert answer["model_run"]["privacy"]["boundary"] == "service"
        after = client.get("/api/documents/" + doc["id"]).json()
        assert before == after
        report["document_unchanged"] = True
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if args.allow_api:
            assert report["model"]["mode"] == "model", "Model or grounding failure recorded in output"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/agent-interface-check.json")
    parser.add_argument("--allow-api", action="store_true")
    asyncio.run(probe(parser.parse_args()))
