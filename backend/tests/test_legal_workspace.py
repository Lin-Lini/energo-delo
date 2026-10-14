import csv
import hashlib
import io
import json
import sqlite3

import pytest
from app.config import Settings
from app.domain import Evidence, ExtractedField, ExtractionResult, Issue
from app.main import create_app
from app.store import Store
from app.work_items import WorkService
from fastapi.testclient import TestClient


@pytest.fixture
def workspace(tmp_path):
    app = create_app(
        Settings(runtime_dir=tmp_path / "runtime", cache_dir=tmp_path / "cache", auto_mail=False),
        run_worker=False,
    )
    ids = []
    for n in range(24):
        p = tmp_path / f"document-{n}.pdf"
        p.write_bytes(f"sample-{n}".encode())
        doc, _ = app.state.store.add_document(
            ("=SUM(1;2).pdf" if n == 0 else f"Документ {n}.pdf"),
            p,
            hashlib.sha256(p.read_bytes()).hexdigest(),
            app.state.store.create_batch(),
        )
        app.state.store.finish(
            doc,
            ExtractionResult(
                document_type="legal_act",
                table="legal",
                needs_lawyer=n != 23,
                fields={
                    "дело_номер": ExtractedField(
                        value=f"2-{n}/2026",
                        status="extracted",
                        evidence=Evidence(page=1, quote=f"Дело 2-{n}/2026"),
                    ),
                    "фио": ExtractedField(value="Иванов" if n == 0 else "Петров", status="extracted"),
                },
                issues=[Issue(code="source", message="Проверьте источник")] if n == 1 else [],
            ),
        )
        ids.append(doc)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client, app.state.store, ids


def create(client, document, **kwargs):
    result = client.post("/api/legal-tasks", json={"document_id": document, **kwargs})
    assert result.status_code == 201, result.text
    return result.json()


def test_queue_is_paginated_searches_case_debtor_and_literal_punctuation(workspace):
    client, _, ids = workspace
    data = client.get("/api/legal-workspace?page_size=10").json()
    assert data["total"] == 23 and len(data["items"]) == 10
    assert data["summary"]["unassigned"] == 23
    second = client.get("/api/legal-workspace?page_size=10&page=2").json()
    assert not {x["document"]["id"] for x in data["items"]} & {x["document"]["id"] for x in second["items"]}
    for query in ("ивАНОВ", "2-0/2026"):
        result = client.get("/api/legal-workspace", params={"query": query}).json()
        assert [i["document"]["id"] for i in result["items"]] == [ids[0]]
    assert client.get("/api/legal-workspace?query=%25").json()["total"] == 0
    assert client.get("/api/legal-workspace?only_issues=true").json()["total"] == 1
    assert client.get("/api/legal-workspace?priority=invalid").status_code == 422


def test_manual_assignment_needs_reason_and_preserves_extraction(workspace):
    client, store, ids = workspace
    original = store.get(ids[23])["result"]
    assert client.post("/api/legal-tasks", json={"document_id": ids[23]}).status_code == 409
    task = create(
        client,
        ids[23],
        reason="Проверить направление взыскания",
        title="Ручная проверка",
        priority="high",
        tags=[" долг ", "долг"],
    )
    assert task["tags"] == ["долг"] and task["priority"] == "high"
    assert client.get("/api/legal-workspace").json()["total"] == 24
    assert store.get(ids[23])["result"] == original
    assert client.post("/api/legal-tasks", json={"document_id": ids[23]}).json()["id"] == task["id"]
    assert store.get(ids[23])["audit"][-1]["payload"]["reason"] == "Проверить направление взыскания"


def test_checklist_and_resolution_block_completion_and_concurrent_write(workspace):
    client, store, ids = workspace
    item = {"id": "source", "label": "Сверить оригинал", "done": False, "required": True}
    task = create(
        client,
        ids[0],
        assignee="Юрист",
        checklist=[item],
        due_note="Внутренний контроль",
        due_at="2026-10-15T12:00:00+03:00",
    )
    url = "/api/legal-tasks/" + task["id"]
    assert (
        client.patch(url, json={"revision": 0, "status": "completed", "resolution": "Проверено"}).status_code
        == 422
    )
    assert client.patch(url, json={"revision": 0, "checklist": [item, item]}).status_code == 422
    for key in ("priority", "kind", "checklist", "tags", "due_note"):
        assert client.patch(url, json={"revision": 0, key: None}).status_code == 422
    response = client.patch(url, json={"revision": 0, "status": "waiting", "comment": "Запросили материалы"})
    assert response.status_code == 200 and response.json()["revision"] == 1
    assert client.patch(url, json={"revision": 0, "comment": "Потерянная правка"}).status_code == 409
    assert (
        client.patch(
            url,
            json={
                "revision": 1,
                "status": "completed",
                "resolution": "Сверено с оригиналом",
                "checklist": [item | {"done": True}],
            },
        ).status_code
        == 200
    )
    data = client.get("/api/legal-workspace?status=completed").json()
    assert len(data["items"]) == 1 and data["summary"]["completed"] == 1
    assert store.get(ids[0])["audit"][-1]["payload"]["changes"]["checklist"][0]["done"]


def test_filters_priority_due_tag_kind_assignee_and_csv_all_rows(workspace):
    client, _, ids = workspace
    create(
        client,
        ids[0],
        assignee="Анна",
        priority="urgent",
        kind="claim",
        tags=["Энергия"],
        due_at="2020-01-01T23:00:00-03:00",
    )
    create(client, ids[1], assignee="Борис", priority="low", kind="review")
    data = client.get(
        "/api/legal-workspace?priority=urgent&due=overdue&assignee=Анна&tag=энергия&kind=claim"
    ).json()
    assert [i["document"]["id"] for i in data["items"]] == [ids[0]]
    assert data["summary"]["overdue"] == 1
    export = client.get("/api/legal-workspace/export?page_size=1")
    assert export.status_code == 200
    rows = list(csv.reader(io.StringIO(export.content.decode("utf-8-sig")), delimiter=";"))
    assert len(rows) == 24  # all 23 matches, not only the requested page
    assert next(r[0] for r in rows[1:] if "SUM" in r[0]).startswith("'=")
    filtered = client.get("/api/legal-workspace/export?priority=urgent").content.decode("utf-8-sig")
    assert len(list(csv.reader(io.StringIO(filtered), delimiter=";"))) == 2


def test_existing_task_table_migrates_without_resetting_work(tmp_path):
    store = Store(tmp_path)
    with sqlite3.connect(store.database) as db:
        db.execute(
            "CREATE TABLE legal_tasks(id TEXT PRIMARY KEY,document_id TEXT NOT NULL UNIQUE,assignee TEXT NOT NULL,status TEXT NOT NULL,comment TEXT NOT NULL,resolution TEXT NOT NULL,due_at TEXT,revision INTEGER NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO legal_tasks VALUES('old','doc','Юрист','in_progress','Заметка','',NULL,7,'2026-01-01','2026-01-02')"
        )
    service = WorkService(store)
    task = service.tasks()[0]
    assert task["revision"] == 7 and task["comment"] == "Заметка"
    assert task["checklist"] == [] and task["priority"] == "normal"
    assert WorkService(Store(tmp_path)).tasks() == service.tasks()


def test_large_export_refuses_truncation(workspace):
    client, store, _ = workspace
    with store.connect() as db:
        row = dict(db.execute("SELECT * FROM documents LIMIT 1").fetchone())
        for i in range(5001):
            row.update(id=f"bulk-{i}", sha256=f"digest-{i}")
            db.execute(
                "INSERT INTO documents(" + ",".join(row) + ") VALUES(" + ",".join("?" for _ in row) + ")",
                list(row.values()),
            )
    assert client.get("/api/legal-workspace/export").status_code == 422


def test_queue_preserves_uncertain_fact_and_source_quote(workspace):
    client, store, ids = workspace
    result = store.get(ids[0])["result"]
    result["fields"]["дз_осн"] = {
        "value": 12000,
        "status": "uncertain",
        "confidence": 0.4,
        "evidence": {"page": 2, "quote": "Просит взыскать 12000 рублей", "method": "ocr"},
    }
    with store.connect() as db:
        db.execute(
            "UPDATE documents SET result=? WHERE id=?", (json.dumps(result, ensure_ascii=False), ids[0])
        )
    fact = client.get("/api/legal-workspace?query=2-0/2026").json()["items"][0]["document"]["facts"]["дз_осн"]
    assert fact["status"] == "uncertain" and fact["evidence"]["quote"].startswith("Просит")


def test_registry_search_uses_case_debtor_identifiers_and_pagination(workspace):
    client, store, ids = workspace
    for query in ("ИВАНОВ", "2-0/2026"):
        result = client.get("/api/documents", params={"query": query, "page": 1, "page_size": 10}).json()
        assert [d["id"] for d in result["items"]] == [ids[0]]
    result = store.get(ids[0])["result"]
    result["fields"]["инн"] = {
        "value": "123456789012",
        "status": "extracted",
        "confidence": 1,
        "evidence": {},
    }
    with store.connect() as db:
        # Match Store.finish's UTF-8 JSON: older SQLite cannot resolve escaped Unicode keys by path.
        db.execute("UPDATE documents SET result=? WHERE id=?", (json.dumps(result, ensure_ascii=False), ids[0]))
    assert client.get("/api/documents?query=123456789012&page=1").json()["total"] == 1
    assert client.get("/api/documents?query=%25&page=1").json()["total"] == 0
