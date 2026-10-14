"""Exercise bulk work only against the isolated, synthetic workspace demonstration."""

import argparse
import json
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pymupdf
from verify_procedural_deadlines import get, save, snapshot

ROOT = Path(__file__).resolve().parents[1]


def exercise(client, output):
    if output.exists():
        raise ValueError("Use a new verification directory")
    docs = {d["id"]: d for d in get(client, "/api/documents")}
    assert docs and all(
        d["filename"].startswith(("workspace-", "deadline-demo-", "bulk-demo-")) for d in docs.values()
    ), "Use only the isolated synthetic demonstration registry"
    before = snapshot(client)
    manual = [t for t in before["tasks"] if t["status"] != "completed" and not t["deadline_calculation"]]
    automatic = next(t for t in before["tasks"] if t["deadline_calculation"])
    assert len(manual) >= 2
    regular, stale = manual[:2]
    pdf = pymupdf.open(ROOT / "data/raw/courts_anonymized/ocr/orders_electronic/ocr_006.pdf")
    pdf.set_metadata({**pdf.metadata, "title": "Synthetic bulk assignment demonstration v1"})
    raw = pdf.tobytes()
    pdf.close()
    output.mkdir(parents=True)
    client.post(
        "/api/batches", files={"files": ("bulk-demo-order.pdf", raw, "application/pdf")}
    ).raise_for_status()
    started = time.monotonic()
    while time.monotonic() - started < 180:
        doc = next((d for d in get(client, "/api/documents") if d["filename"] == "bulk-demo-order.pdf"), None)
        if doc and doc["status"] not in ("queued", "processing"):
            break
        time.sleep(1)
    else:
        raise AssertionError("Demo document did not finish")
    selections = [
        {"document_id": t["document_id"], "task_id": t["id"], "revision": t["revision"]}
        for t in (regular, automatic, stale)
    ]
    selections.append({"document_id": doc["id"], "task_id": None, "revision": None})
    payload = {
        "selections": selections,
        "assignee": "Анна",
        "priority": "high",
        "add_tags": ["Учебный пакет"],
        "due_mode": "set",
        "due_at": "2026-10-22T16:00:00+03:00",
        "due_note": "Учебный внутренний контроль",
        "create_missing": True,
        "new_title": "Пакетная проверка комплекта документов",
        "reason": "Учебное ручное направление юристу",
        "checklist_preset": "basic",
    }
    prior = get(client, "/api/legal-tasks")
    plan = client.post("/api/legal-bulk/preview", json=payload).raise_for_status().json()
    assert plan["ready"] == 3
    assert get(client, "/api/legal-tasks") == prior
    assert plan["entries"][1]["status"] == "blocked" and "Процессуальный" in plan["entries"][1]["message"]
    client.patch(
        "/api/legal-tasks/" + stale["id"],
        json={
            "revision": stale["revision"],
            "comment": "Учебная проверка конфликта: запись изменена после просмотра",
        },
    ).raise_for_status()
    result = client.post(f"/api/legal-bulk/{plan['id']}/apply").raise_for_status().json()
    assert result["applied"] == 2
    assert result["entries"][2]["status"] == "blocked" and "изменилось" in result["entries"][2]["message"]
    after = snapshot(client)
    assert next(t for t in after["tasks"] if t["id"] == automatic["id"]) == automatic
    assert all(
        after["documents"][doc_id]["result"] == old["result"] for doc_id, old in before["documents"].items()
    )
    assert client.post(f"/api/legal-bulk/{plan['id']}/apply").raise_for_status().json() == result
    assert snapshot(client) == after
    save(output / "preview.json", plan)
    save(output / "result.json", result)
    save(output / "before-restart.json", after)
    save(
        output / "exercise-report.json",
        {
            "status": "passed",
            "plan_id": plan["id"],
            "selected": 4,
            "preview_ready": 3,
            "applied": 2,
            "calculated_deadline_preserved": True,
            "changed_revision_rejected": True,
            "repeated_request_result_equal": True,
            "repeat_did_not_change_revisions_or_audit": True,
            "new_assignment_created": True,
            "extracted_facts_preserved": True,
            "paid_api_calls": 0,
        },
    )


def verify(client, output):
    expected = json.loads((output / "before-restart.json").read_text())
    assert snapshot(client) == expected
    report = json.loads((output / "exercise-report.json").read_text())
    saved = get(client, f"/api/legal-bulk/{report['plan_id']}")
    assert saved["result"] == json.loads((output / "result.json").read_text())
    assert (
        client.post(f"/api/legal-bulk/{report['plan_id']}/apply").raise_for_status().json() == saved["result"]
    )
    assert snapshot(client) == expected
    save(
        output / "restart-report.json",
        {
            "status": "passed",
            "tasks_preserved": len(expected["tasks"]),
            "originals_verified_by_sha256": len(expected["documents"]),
            "operation_result_preserved": True,
            "retry_after_restart_did_not_repeat_changes": True,
        },
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("exercise", "verify"))
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    url = urlparse(args.base_url)
    if url.scheme != "http" or url.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("Use an isolated local server")
    with httpx.Client(base_url=args.base_url, timeout=30) as client:
        (exercise if args.action == "exercise" else verify)(client, args.output)
    print(args.action + ": passed")


if __name__ == "__main__":
    main()
