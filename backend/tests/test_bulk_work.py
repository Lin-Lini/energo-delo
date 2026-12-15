import hashlib
from concurrent.futures import ThreadPoolExecutor

import pytest
from app.config import Settings
from app.domain import ExtractionResult
from app.main import create_app
from fastapi.testclient import TestClient


@pytest.fixture
def bulk(tmp_path):
    app = create_app(
        Settings(runtime_dir=tmp_path / "run", cache_dir=tmp_path / "cache", auto_mail=False),
        run_worker=False,
    )
    ids = []
    for n in range(4):
        p = tmp_path / f"sample{n}.pdf"
        p.write_bytes(f"synthetic-{n}".encode())
        doc, _ = app.state.store.add_document(
            p.name, p, hashlib.sha256(p.read_bytes()).hexdigest(), app.state.store.create_batch()
        )
        app.state.store.finish(
            doc, ExtractionResult(document_type="legal_act", table="legal", needs_lawyer=n != 2)
        )
        ids.append(doc)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client, app, ids


def task(client, doc, **changes):
    return client.post("/api/legal-tasks", json={"document_id": doc, **changes}).raise_for_status().json()


def selection(doc, t=None):
    return {"document_id": doc, "task_id": t["id"] if t else None, "revision": t["revision"] if t else None}


def preview(client, selections, **changes):
    return (
        client.post("/api/legal-bulk/preview", json={"selections": selections, **changes})
        .raise_for_status()
        .json()
    )


def apply(client, plan):
    return client.post(f"/api/legal-bulk/{plan['id']}/apply").raise_for_status().json()


def test_preview_does_not_write_assignments_and_apply_preserves_calculated_deadline(bulk):
    client, app, ids = bulk
    a = task(client, ids[0], tags=["Исходная"])
    b = task(
        client,
        ids[1],
        deadline={
            "rule_id": "gpk_order_objection",
            "received_on": "2026-10-14",
            "receipt_note": "Учебное вручение",
            "confirmed": True,
        },
    )
    before = {d: app.state.store.get(d) for d in ids}
    plan = preview(
        client,
        [selection(ids[0], a), selection(ids[1], b), selection(ids[2])],
        assignee="Анна",
        priority="high",
        add_tags=["Новая"],
        create_missing=True,
        reason="Учебное ручное назначение",
        due_mode="set",
        due_at="2026-11-01T12:00:00+03:00",
        due_note="Внутренний контроль",
    )
    assert plan["ready"] == 2
    assert "Процессуальный" in plan["entries"][1]["message"]
    assert {t["id"]: t for t in client.get("/api/legal-tasks").json()} == {a["id"]: a, b["id"]: b}
    assert all(app.state.store.get(d)["audit"] == before[d]["audit"] for d in ids)
    result = apply(client, plan)
    assert result["applied"] == 2 and result["entries"][1]["status"] == "blocked"
    tasks = {t["document_id"]: t for t in client.get("/api/legal-tasks").json()}
    assert tasks[ids[0]]["assignee"] == "Анна" and tasks[ids[0]]["tags"] == ["Исходная", "Новая"]
    assert tasks[ids[1]] == b
    assert tasks[ids[2]]["checklist"] and tasks[ids[2]]["reason"] == "Учебное ручное назначение"
    assert all(app.state.store.get(d)["result"] == before[d]["result"] for d in ids)
    audits = {d: app.state.store.get(d)["audit"] for d in ids}
    assert apply(client, plan) == result
    assert all(app.state.store.get(d)["audit"] == audits[d] for d in ids)
    assert client.get(f"/api/legal-bulk/{plan['id']}").json()["result"] == result


def test_revision_and_new_assignment_races_are_reported_per_document(bulk):
    client, _, ids = bulk
    a = task(client, ids[0])
    plan = preview(client, [selection(ids[0], a), selection(ids[1])], priority="urgent", create_missing=True)
    client.patch(f"/api/legal-tasks/{a['id']}", json={"revision": 0, "priority": "low"}).raise_for_status()
    other = task(client, ids[1], assignee="Борис")
    result = apply(client, plan)
    assert result["applied"] == 0
    assert all(e["status"] == "blocked" and "изменилось" in e["message"] for e in result["entries"])
    tasks = {t["id"]: t for t in client.get("/api/legal-tasks").json()}
    assert tasks[a["id"]]["priority"] == "low" and tasks[other["id"]] == other


def test_noop_completed_and_missing_reason_remain_unchanged(bulk):
    client, _, ids = bulk
    a = task(client, ids[0])
    b = task(client, ids[1], assignee="Анна")
    b = (
        client.patch(
            f"/api/legal-tasks/{b['id']}",
            json={"revision": 0, "status": "completed", "resolution": "Учебная проверка завершена"},
        )
        .raise_for_status()
        .json()
    )
    plan = preview(
        client,
        [selection(ids[0], a), selection(ids[1], b), selection(ids[2])],
        priority="normal",
        create_missing=True,
    )
    assert [e["status"] for e in plan["entries"]] == ["unchanged", "blocked", "blocked"]
    assert apply(client, plan)["applied"] == 0
    assert len(client.get("/api/legal-tasks").json()) == 2


def test_two_concurrent_retries_apply_once(bulk):
    client, app, ids = bulk
    a = task(client, ids[0])
    plan = preview(client, [selection(ids[0], a)], priority="urgent")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: apply(client, plan), range(2)))
    assert results[0] == results[1] and results[0]["applied"] == 1
    assert client.get("/api/legal-tasks").json()[0]["revision"] == 1
    assert len([a for a in app.state.store.get(ids[0])["audit"] if a["action"] == "task_bulk_applied"]) == 1


def test_unexpected_failure_rolls_back_items_and_result_then_retry_is_safe(bulk, monkeypatch):
    from app.work_items import WorkService

    client, app, ids = bulk
    tasks = [task(client, d) for d in ids[:2]]
    plan = preview(client, [selection(d, t) for d, t in zip(ids, tasks)], priority="high")
    original = WorkService.update

    def fail_second(self, task_id, *args, **kwargs):
        if task_id == tasks[1]["id"]:
            raise RuntimeError("synthetic storage failure")
        return original(self, task_id, *args, **kwargs)

    monkeypatch.setattr(WorkService, "update", fail_second)
    with pytest.raises(RuntimeError, match="synthetic storage failure"):
        apply(client, plan)
    assert all(t["revision"] == 0 for t in client.get("/api/legal-tasks").json())
    assert client.get(f"/api/legal-bulk/{plan['id']}").json()["result"] is None
    assert all(
        not any(e["action"] == "task_bulk_applied" for e in app.state.store.get(d)["audit"]) for d in ids
    )
    monkeypatch.setattr(WorkService, "update", original)
    assert apply(client, plan)["applied"] == 2


def test_expired_plan_and_unknown_document(bulk):
    client, app, ids = bulk
    plan = preview(client, [selection(ids[0]), selection("missing")], create_missing=True)
    assert plan["entries"][1]["status"] == "blocked"
    with app.state.store.connect() as db:
        db.execute(
            "UPDATE legal_bulk_plans SET expires_at=? WHERE id=?", ("2000-01-01T00:00:00+00:00", plan["id"])
        )
    assert client.post(f"/api/legal-bulk/{plan['id']}/apply").status_code == 409
    assert client.get("/api/legal-tasks").json() == []


@pytest.mark.parametrize(
    "change",
    [
        {},
        {"status": "completed"},
        {"due_mode": "set"},
        {"due_mode": "clear", "due_note": ""},
        {"due_mode": "keep", "due_at": "2026-10-14T00:00:00Z"},
        {"add_tags": ["a" * 41]},
        {"selections": []},
    ],
)
def test_rejects_invalid_or_unsupported_mutations(bulk, change):
    client, _, ids = bulk
    response = client.post("/api/legal-bulk/preview", json={"selections": [selection(ids[0])], **change})
    assert response.status_code == 422
