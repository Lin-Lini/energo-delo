"""Exercise an isolated local Docker server without changing its existing tasks.

Creates one separate anonymized demonstration document. Receipt events and regional
holidays are synthetic test data, not assertions about the underlying court case.
"""

import argparse
import hashlib
import json
import time
from pathlib import Path
from urllib.parse import urlparse

import fitz
import httpx

ROOT = Path(__file__).resolve().parents[1]


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def get(client, path):
    return client.get(path).raise_for_status().json()


def snapshot(client):
    tasks = sorted(get(client, "/api/legal-tasks"), key=lambda t: t["id"])
    documents = {}
    for task in tasks:
        doc = get(client, "/api/documents/" + task["document_id"])
        original = client.get(f"/api/documents/{doc['id']}/file").raise_for_status().content
        assert hashlib.sha256(original).hexdigest() == doc["sha256"]
        documents[doc["id"]] = {k: doc[k] for k in ("sha256", "result", "audit")}
    return {"tasks": tasks, "documents": documents}


def exercise(client, output, baseline):
    if output.exists():
        raise ValueError("Use a fresh verification directory")
    output.mkdir(parents=True)
    if baseline:
        before = json.loads(baseline.read_text())
        current = {t["id"]: t for t in get(client, "/api/legal-tasks")}
        for old in before["tasks"]:
            assert {k: current[old["id"]][k] for k in old} == old
            assert current[old["id"]]["deadline_calculation"] is None
        for doc_id, old in before["documents"].items():
            new = get(client, "/api/documents/" + doc_id)
            assert all(new[k] == old[k] for k in ("sha256", "result", "audit"))
    control = [
        ("gpk_order_objection", "2026-10-14", "2026-10-28"),
        ("gpk_order_objection", "2026-12-25", "2027-01-19"),
        ("gpk_default_cancellation", "2026-03-06", "2026-03-18"),
        ("fssp_voluntary", "2026-05-08", "2026-05-18"),
        ("fssp_voluntary", "2027-02-19", "2027-03-01"),
        ("fssp_complaint_knowledge", "2027-05-07", "2027-05-24"),
    ]
    inputs = {
        "rule_id": "gpk_order_objection",
        "received_on": "2026-12-25",
        "timezone": "Europe/Moscow",
        "receipt_note": "Учебная дата получения для проверки календаря",
        "confirmed": True,
        "additional_nonworking": [],
    }
    results = []
    for rule, received, expected in control:
        response = client.post(
            "/api/deadlines/calculate", json={**inputs, "rule_id": rule, "received_on": received}
        )
        result = response.raise_for_status().json()
        assert result["due_date"] == expected
        results.append(
            {"rule": rule, "received": received, "expected": expected, "actual": result["due_date"]}
        )
    assert (
        client.post("/api/deadlines/calculate", json={**inputs, "received_on": "2027-12-30"}).status_code
        == 422
    )
    regional = (
        client.post(
            "/api/deadlines/calculate",
            json={
                **inputs,
                "received_on": "2026-10-14",
                "timezone": "Asia/Kamchatka",
                "additional_nonworking": [{"date": "2026-10-28", "reason": "Учебный региональный акт"}],
            },
        )
        .raise_for_status()
        .json()
    )
    assert regional["due_at"] == "2026-10-29T23:59:59.999999+12:00"
    pdf = fitz.open(ROOT / "data/raw/courts_anonymized/ocr/orders_electronic/ocr_006.pdf")
    pdf.set_metadata({**pdf.metadata, "title": "Synthetic procedural deadline demonstration v1"})
    document_bytes = pdf.tobytes()
    pdf.close()
    client.post(
        "/api/batches", files={"files": ("deadline-demo-order.pdf", document_bytes, "application/pdf")}
    ).raise_for_status()
    started = time.monotonic()
    while time.monotonic() - started < 180:
        docs = get(client, "/api/documents")
        doc = next((d for d in docs if d["filename"] == "deadline-demo-order.pdf"), None)
        if doc and doc["status"] not in ("queued", "processing"):
            break
        time.sleep(1)
    else:
        raise AssertionError("Document did not finish")
    original = get(client, "/api/documents/" + doc["id"])
    assert original["result"] is not None
    payload = {
        "document_id": doc["id"],
        "assignee": "Анна",
        "kind": "objection",
        "priority": "high",
        "title": "Учебный расчёт срока: возражения на приказ",
        "deadline": inputs,
        "reason": "Учебная проверка расчёта; дата получения вымышлена",
        "tags": ["Проверка сроков"],
        "due_note": "Демонстрационный расчёт. Событие получения вымышлено.",
    }
    assert (
        client.post(
            "/api/legal-tasks", json={**payload, "deadline": {**inputs, "confirmed": False}}
        ).status_code
        == 422
    )
    task = client.post("/api/legal-tasks", json=payload).raise_for_status().json()
    assert task["due_at"] == "2027-01-19T23:59:59.999999+03:00"
    assert get(client, "/api/documents/" + doc["id"])["result"] == original["result"]
    changed = (
        client.patch(
            "/api/legal-tasks/" + task["id"],
            json={"revision": 0, "comment": "Учебный срок: проверить источник получения"},
        )
        .raise_for_status()
        .json()
    )
    assert changed["deadline_calculation"] == task["deadline_calculation"]
    assert (
        client.patch("/api/legal-tasks/" + task["id"], json={"revision": 0, "deadline": inputs}).status_code
        == 409
    )
    save(output / "calculation.json", task["deadline_calculation"])
    save(output / "before-restart.json", snapshot(client))
    save(
        output / "exercise-report.json",
        {
            "status": "passed",
            "calendar_controls": results,
            "regional_timezone_control": regional["due_at"],
            "unsupported_year_rejected": True,
            "unconfirmed_save_rejected": True,
            "revision_conflict_rejected": True,
            "migration_prior_tasks_unchanged": len(before["tasks"]) if baseline else None,
            "task_id": task["id"],
            "document_id": doc["id"],
            "original_sha256": original["sha256"],
            "paid_api_calls": 0,
            "receipt_event": "synthetic",
        },
    )


def verify(client, output):
    expected = json.loads((output / "before-restart.json").read_text())
    actual = snapshot(client)
    assert actual == expected, "Tasks, calculation snapshots, documents or audit changed after restart"
    save(
        output / "restart-report.json",
        {
            "status": "passed",
            "tasks_preserved": len(actual["tasks"]),
            "originals_verified_by_sha256": len(actual["documents"]),
            "calculations_and_audit_preserved": True,
            "health": get(client, "/api/health"),
        },
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("exercise", "verify"))
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    url = urlparse(args.base_url)
    if url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Use an isolated local server")
    with httpx.Client(base_url=args.base_url, timeout=30) as client:
        if args.action == "exercise":
            exercise(client, args.output, args.baseline)
        else:
            verify(client, args.output)
    print(args.action + ": passed")


if __name__ == "__main__":
    main()
