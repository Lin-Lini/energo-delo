"""Exercise an empty isolated server and verify durable lawyer work after restart.

seed refuses a nonempty registry. Only anonymized repository fixtures are used;
document links in this test are artificial and do not assert real case identity.
"""

import argparse
import hashlib
import json
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {
    "workspace-order-a.pdf": ROOT / "data/raw/courts_anonymized/ocr/orders_electronic/ocr_006.pdf",
    "workspace-order-b.pdf": ROOT / "data/raw/courts_anonymized/ocr/orders_electronic/ocr_007.pdf",
    "workspace-legal-act.pdf": ROOT / "data/legal_acts/Акт_11.pdf",
}


def saved(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def get(client, path):
    response = client.get(path)
    response.raise_for_status()
    return response.json()


def post(client, path, data):
    response = client.post(path, json=data)
    response.raise_for_status()
    return response.json()


def snapshot(client):
    tasks = sorted(get(client, "/api/legal-tasks"), key=lambda item: item["id"])
    docs = {}
    for task in tasks:
        doc = get(client, "/api/documents/" + task["document_id"])
        docs[doc["id"]] = {"sha256": doc["sha256"], "result": doc["result"], "audit": doc["audit"]}
    case = get(client, "/api/documents/" + tasks[0]["document_id"] + "/related")
    links = sorted(case["confirmed_links"], key=lambda item: (item["source_id"], item["target_id"]))
    return {"tasks": tasks, "documents": docs, "links_for_first_task": links}


def seed(client, output):
    if output.exists():
        raise ValueError("Use a new verification output directory")
    assert get(client, "/api/overview")["total"] == 0, "seed requires an empty isolated registry"
    output.mkdir(parents=True)
    response = client.post(
        "/api/batches",
        files=[("files", (name, source.read_bytes(), "application/pdf")) for name, source in SOURCES.items()],
    )
    response.raise_for_status()
    started = time.monotonic()
    while time.monotonic() - started < 180:
        overview = get(client, "/api/overview")
        if not overview["processing"] and overview["total"] == 3:
            break
        time.sleep(1)
    else:
        raise AssertionError("Documents did not finish in 180 seconds")
    assert overview["processed"] == 3 and overview["errors"] == 0
    docs = {d["filename"]: d for d in get(client, "/api/documents")}
    for name, source in SOURCES.items():
        assert docs[name]["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    first, second, third = [docs[name]["id"] for name in SOURCES]
    checklist = [
        {"id": "source", "label": "Сверить оригинал", "done": False, "required": True},
        {"id": "money", "label": "Проверить роли денежных сумм", "done": False, "required": True},
    ]
    task = post(
        client,
        "/api/legal-tasks",
        {
            "document_id": first,
            "title": "Сверить суммы и комплект документов",
            "assignee": "Анна",
            "priority": "urgent",
            "kind": "review",
            "due_at": "2026-10-12T12:00:00+03:00",
            "due_note": "Учебный срок внутреннего контроля",
            "tags": ["Энергоснабжение", "Проверить суммы"],
            "checklist": checklist,
            "reason": "Учебное ручное поручение: проверка комплектности документов",
        },
    )
    url = "/api/legal-tasks/" + task["id"]
    blocked = client.patch(url, json={"revision": 0, "status": "completed", "resolution": "Проверено"})
    assert blocked.status_code == 422
    change = client.patch(
        url,
        json={
            "revision": 0,
            "status": "in_progress",
            "comment": "Проверить состав долга по оригиналу и связанным документам.",
            "checklist": [checklist[0] | {"done": True}, checklist[1]],
        },
    )
    change.raise_for_status()
    stale = client.patch(url, json={"revision": 0, "comment": "Устаревшая правка"})
    assert stale.status_code == 409
    second_task = post(
        client,
        "/api/legal-tasks",
        {
            "document_id": second,
            "assignee": "Анна",
            "title": "Запросить недостающие материалы",
            "priority": "normal",
            "kind": "enforcement",
            "due_at": "2026-10-18T16:00:00+03:00",
            "reason": "Учебное сопоставление источников",
        },
    )
    response = client.patch(
        "/api/legal-tasks/" + second_task["id"],
        json={"revision": 0, "status": "waiting", "comment": "Ожидается ответ по учебному запросу."},
    )
    response.raise_for_status()
    post(
        client,
        "/api/legal-tasks",
        {
            "document_id": third,
            "assignee": "Борис",
            "title": "Изучить основания направления акта юристу",
            "priority": "high",
            "kind": "review",
            "due_at": "2026-10-15T15:00:00+03:00",
            "checklist": checklist,
        },
    )
    post(client, "/api/document-links", {"source_id": first, "target_id": second, "relation": "same_case"})
    dossier = get(client, f"/api/documents/{first}/case")
    assert len(dossier["documents"]) == 2
    queue = get(client, "/api/legal-workspace")
    assert queue["total"] == 3 and queue["summary"]["overdue"] == 1 and queue["summary"]["waiting"] == 1
    overdue = get(client, "/api/legal-workspace?due=overdue&priority=urgent")
    assert overdue["items"][0]["document"]["id"] == first and overdue["total"] == 1
    case_number = get(client, "/api/documents/" + first)["result"]["fields"]["дело_номер"]["value"]
    response = client.get("/api/documents", params={"query": str(case_number), "page": 1})
    assert response.json()["total"] >= 1
    export = client.get("/api/legal-workspace/export?page_size=1")
    export.raise_for_status()
    assert len(export.content.decode("utf-8-sig").splitlines()) == 4
    (output / "queue.csv").write_bytes(export.content)
    before = snapshot(client)
    saved(output / "before-restart.json", before)
    saved(
        output / "seed-report.json",
        {
            "documents": 3,
            "tasks": 3,
            "overdue": 1,
            "waiting": 1,
            "required_checklist_block": blocked.status_code,
            "stale_revision": stale.status_code,
            "csv_rows": 3,
            "linked_case_documents": 2,
            "registry_case_search": True,
            "paid_calls": 0,
            "artificial_test_links": True,
            "elapsed_seconds": round(time.monotonic() - started, 2),
        },
    )
    print(json.dumps({"seed": "passed", "documents": 3, "tasks": 3, "originals_unchanged": True}))


def verify(client, output):
    before = json.loads((output / "before-restart.json").read_text())
    after = snapshot(client)
    assert before == after, "Tasks, sources, notes, checklists, links or audit changed after restart"
    for doc_id, doc in after["documents"].items():
        response = client.get(f"/api/documents/{doc_id}/file")
        response.raise_for_status()
        assert hashlib.sha256(response.content).hexdigest() == doc["sha256"]
    health = get(client, "/api/health")
    assert health["status"] == "ok" and health["ocr_available"]
    saved(
        output / "restart-report.json",
        {
            "persistence": "passed",
            "tasks": len(after["tasks"]),
            "preserved": [
                "priorities",
                "assignees",
                "due_at",
                "due_note",
                "tags",
                "checklist",
                "comments",
                "status",
                "revision",
                "source_fields",
                "audit",
                "document_links",
            ],
            "original_sha256_verified": len(after["documents"]),
            "health": health["status"],
        },
    )
    print(json.dumps({"restart_persistence": "passed", "tasks": 3}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("seed", "verify"))
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    parsed = urlparse(args.base_url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("Verification requires a local isolated server")
    with httpx.Client(base_url=args.base_url, timeout=30) as client:
        {"seed": seed, "verify": verify}[args.action](client, args.output)
