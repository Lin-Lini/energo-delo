import hashlib
import smtplib
from concurrent.futures import ThreadPoolExecutor

import pytest
from app.config import Settings
from app.domain import ExtractedField, ExtractionResult
from app.mail import MailService
from app.main import create_app
from app.store import Store
from fastapi.testclient import TestClient


@pytest.fixture
def product(tmp_path):
    users = tmp_path / "users.local.toml"
    tokens = {
        role: role + "-synthetic-token-12345678901234567890"
        for role in ("admin", "operator", "lawyer", "another-lawyer")
    }
    users.write_text(
        "\n".join(
            f'[users.{role}]\nrole="{("lawyer" if role == "another-lawyer" else role)}"\ntoken="{token}"'
            for role, token in tokens.items()
        )
    )
    cfg = Settings(
        runtime_dir=tmp_path / "runtime",
        cache_dir=tmp_path / "cache",
        auto_mail=False,
        access_enabled=True,
        access_users_file=users,
        mail_retry_delay_seconds=1,
    )
    app = create_app(cfg, run_worker=False)
    ids = []
    for n in range(3):
        source = tmp_path / f"doc{n}.pdf"
        source.write_bytes(f"%PDF-test-{n}".encode())
        doc_id, _ = app.state.store.add_document(
            source.name,
            source,
            hashlib.sha256(source.read_bytes()).hexdigest(),
            app.state.store.create_batch(),
        )
        app.state.store.finish(
            doc_id,
            ExtractionResult(
                document_type="legal_act",
                table="legal",
                needs_lawyer=True,
                fields={
                    "дело_номер": ExtractedField(
                        value="0001/2026" if n < 2 else "different", status="extracted"
                    )
                },
            ),
        )
        ids.append(doc_id)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield (
            app,
            cfg,
            client,
            ids,
            {role: {"Authorization": "Bearer " + value} for role, value in tokens.items()},
        )


@pytest.mark.parametrize(
    "path", ["/api/documents", "/api/export", "/api/copilot/history", "/api/outbox", "/api/legal-tasks"]
)
def test_anonymous_has_no_document_access(product, path):
    _, _, client, _, _ = product
    assert client.get(path).status_code == 401


def test_roles_cannot_be_forged_or_change_admin_configuration(product):
    _, _, client, ids, headers = product
    assert (
        client.post("/api/mail/check", headers=headers["operator"] | {"X-Role": "admin"}).status_code == 403
    )
    assert (
        client.patch(
            "/api/documents/" + ids[0], json={"revision": 0, "updates": {}}, headers=headers["lawyer"]
        ).status_code
        == 403
    )
    assert client.get("/api/documents/" + ids[0] + "/file").status_code == 401
    assert client.get("/api/health").status_code == 200


def test_legal_assignment_revision_resolution_and_audit(product):
    app, _, client, ids, headers = product
    original = app.state.store.get(ids[0])["result"]
    response = client.post(
        "/api/legal-tasks", json={"document_id": ids[0], "assignee": "lawyer"}, headers=headers["operator"]
    )
    assert response.status_code == 201
    task = response.json()
    assert (
        client.post("/api/legal-tasks", json={"document_id": ids[0]}, headers=headers["operator"]).json()[
            "id"
        ]
        == task["id"]
    )
    url = "/api/legal-tasks/" + task["id"]
    assert (
        client.patch(url, json={"revision": 0, "status": "completed"}, headers=headers["lawyer"]).status_code
        == 422
    )
    changed = client.patch(
        url,
        json={"revision": 0, "status": "in_progress", "comment": "Проверяю основания"},
        headers=headers["lawyer"],
    )
    assert changed.status_code == 200 and changed.json()["revision"] == 1
    assert (
        client.patch(
            url,
            json={"revision": 0, "status": "completed", "resolution": "Проверено"},
            headers=headers["lawyer"],
        ).status_code
        == 409
    )
    assert (
        client.patch(
            url,
            json={"revision": 1, "status": "completed", "resolution": "Подготовлено заявление"},
            headers=headers["operator"],
        ).status_code
        == 403
    )
    assert (
        client.patch(
            url,
            json={"revision": 1, "status": "completed", "resolution": "Подготовлено заявление"},
            headers=headers["lawyer"],
        ).status_code
        == 200
    )
    row = app.state.store.get(ids[0])
    assert row["result"] == original
    assert any(r["payload"].get("actor") == "lawyer" for r in row["audit"])


def test_lawyer_cannot_modify_another_assignment(product):
    _, _, client, ids, headers = product
    task = client.post(
        "/api/legal-tasks",
        json={"document_id": ids[0], "assignee": "another-lawyer"},
        headers=headers["operator"],
    ).json()
    assert (
        client.patch(
            "/api/legal-tasks/" + task["id"],
            json={"revision": 0, "status": "in_progress"},
            headers=headers["lawyer"],
        ).status_code
        == 403
    )


def test_operator_can_assign_but_not_claim_completed_checklist(product):
    _, _, client, ids, headers = product
    item = {"id": "source", "label": "Сверить источник", "done": True}
    payload = {"document_id": ids[0], "assignee": "lawyer", "checklist": [item]}
    assert client.post("/api/legal-tasks", json=payload, headers=headers["operator"]).status_code == 403
    payload["checklist"][0]["done"] = False
    task = client.post("/api/legal-tasks", json=payload, headers=headers["operator"]).json()
    assert (
        client.patch(
            "/api/legal-tasks/" + task["id"],
            json={"revision": 0, "checklist": [item | {"done": True}]},
            headers=headers["operator"],
        ).status_code
        == 403
    )
    public = client.get("/api/legal-workspace/options", headers=headers["lawyer"]).json()
    assert public["role"] == "lawyer" and public["actor"] == "lawyer"
    assert set(public["assignees"]) == {"admin", "lawyer", "another-lawyer"}
    assert not any("token" in key.lower() for key in public)
    assert (
        client.patch(
            "/api/legal-tasks/" + task["id"],
            json={"revision": 0, "assignee": "lawyer"},
            headers=headers["lawyer"],
        ).status_code
        == 403
    )


def test_document_links_are_candidates_until_confirmed_and_do_not_merge_data(product):
    app, _, client, ids, headers = product
    original = [app.state.store.get(i)["result"] for i in ids]
    result = client.get("/api/documents/" + ids[0] + "/related", headers=headers["operator"]).json()
    assert [r["document_id"] for r in result["candidates"]] == [ids[1]]
    assert result["confirmed_links"] == []
    payload = {"source_id": ids[0], "target_id": ids[1]}
    assert client.post("/api/document-links", json=payload, headers=headers["lawyer"]).status_code == 403
    assert client.post("/api/document-links", json=payload, headers=headers["operator"]).status_code == 201
    assert client.post("/api/document-links", json=payload, headers=headers["operator"]).status_code == 201
    linked = client.get("/api/documents/" + ids[1] + "/related", headers=headers["lawyer"]).json()
    assert len(linked["confirmed_links"]) == 1
    assert [app.state.store.get(i)["result"] for i in ids] == original
    assert (
        client.post(
            "/api/document-links",
            json={"source_id": ids[0], "target_id": ids[0]},
            headers=headers["operator"],
        ).status_code
        == 422
    )


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (ConnectionRefusedError(), "retry"),
        (smtplib.SMTPDataError(452, b"temporary"), "retry"),
        (smtplib.SMTPDataError(550, b"permanent"), "blocked"),
        (smtplib.SMTPAuthenticationError(454, b"auth"), "blocked"),
        (smtplib.SMTPServerDisconnected(), "blocked"),
    ],
)
def test_queue_only_retries_confirmed_temporary_failures(product, monkeypatch, failure, expected):
    app, cfg, _, ids, _ = product
    mail = app.state.mail

    class Smtp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def send_message(self, message):
            raise failure

    def connect(*args, **kw):
        if isinstance(failure, ConnectionRefusedError):
            raise failure
        return Smtp()

    monkeypatch.setattr("app.mail.smtplib.SMTP", connect)
    mail.queue.enqueue(ids[0])
    assert mail.queue.run_due()
    assert mail.queue.jobs()[0]["status"] == expected
    assert not mail.queue.run_due()
    recreated = MailService(Store(cfg.runtime_dir), cfg)
    assert recreated.queue.jobs() == mail.queue.jobs()
    if expected == "retry":
        for _ in range(2):
            with mail.store.connect() as db:
                db.execute("UPDATE mail_jobs SET next_attempt_at=0")
            assert mail.queue.run_due()
        assert mail.queue.jobs()[0]["status"] == "blocked"
        with mail.store.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM mail_attempts").fetchone()[0] == 3


def test_queued_recipient_change_blocks_automatic_delivery(product, monkeypatch):
    app, cfg, _, ids, _ = product
    app.state.mail.queue.enqueue(ids[0])
    cfg.mail_to = "changed@example.org"
    monkeypatch.setattr(app.state.mail, "send", lambda *_: pytest.fail("Must not silently change recipient"))
    assert app.state.mail.queue.run_due()
    assert app.state.mail.queue.jobs()[0]["status"] == "blocked"


def test_queue_survives_crash_and_explicit_resolution_is_audited(product):
    app, cfg, client, ids, headers = product
    mail = app.state.mail
    mail.queue.enqueue(ids[0])
    row = app.state.store.completed()[0]
    mail_id, _ = mail.reserve(row, cfg.mail_to, "test")
    with mail.store.connect() as db:
        db.execute("UPDATE mail_jobs SET status='running' WHERE document_id=?", (ids[0],))
    recovered = MailService(Store(cfg.runtime_dir), cfg)
    recovered.queue.start()
    recovered.queue.stop()
    assert recovered.queue.jobs()[0]["status"] == "blocked"
    with mail.store.connect() as db:
        db.execute("UPDATE outbox SET status='uncertain' WHERE id=?", (mail_id,))
    response = client.post(
        "/api/mail/jobs/" + ids[0] + "/resolve",
        json={"received": True, "note": "Получатель подтвердил получение"},
        headers=headers["operator"],
    )
    assert response.status_code == 200
    assert mail.queue.jobs()[0]["status"] == "completed"
    assert any(r["action"] == "mail_resolution" for r in mail.store.get(ids[0])["audit"])


def test_two_dispatchers_claim_one_job(product, monkeypatch):
    app, cfg, _, ids, _ = product
    mail = app.state.mail
    mail.queue.enqueue(ids[0])

    class Accepted:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def send_message(self, message):
            pass

    monkeypatch.setattr("app.mail.smtplib.SMTP", lambda *a, **kw: Accepted())
    other = MailService(app.state.store, cfg)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda q: q.run_due(), [mail.queue, other.queue]))
    assert sum(results) == 1
    assert mail.queue.jobs()[0]["status"] == "completed"
    assert mail.send([ids[0]])["skipped"] == 1


def test_case_timeline_and_link_removal(product):
    app, _, client, ids, headers = product
    response = client.post(
        "/api/document-links", json={"source_id": ids[0], "target_id": ids[1]}, headers=headers["operator"]
    )
    assert response.status_code == 201
    view = client.get("/api/documents/" + ids[0] + "/case", headers=headers["lawyer"]).json()
    assert {r["id"] for r in view["documents"]} == set(ids[:2])
    assert not view["truncated"]
    deleted = client.request(
        "DELETE",
        "/api/document-links",
        json={"source_id": ids[0], "target_id": ids[1]},
        headers=headers["operator"],
    )
    assert deleted.json()["deleted"]
    assert (
        len(client.get("/api/documents/" + ids[0] + "/case", headers=headers["lawyer"]).json()["documents"])
        == 1
    )


def test_unregistered_assignee_rejected(product):
    _, _, client, ids, headers = product
    assert (
        client.post(
            "/api/legal-tasks",
            json={"document_id": ids[0], "assignee": "unknown"},
            headers=headers["operator"],
        ).status_code
        == 422
    )


def test_deadline_preview_all_roles_and_assignment_write_boundaries(product):
    app, _, client, ids, headers = product
    calculation = {
        "rule_id": "gpk_order_objection",
        "received_on": "2026-10-14",
        "receipt_note": "Учебное уведомление",
        "confirmed": True,
    }
    for role in ("admin", "lawyer", "operator"):
        assert (
            client.post("/api/deadlines/calculate", json=calculation, headers=headers[role]).status_code
            == 200
        )
    assert client.post("/api/deadlines/calculate", json=calculation).status_code == 401
    created = client.post(
        "/api/legal-tasks",
        json={"document_id": ids[0], "assignee": "lawyer", "deadline": calculation},
        headers=headers["operator"],
    )
    assert created.status_code == 201
    task = created.json()
    url = f"/api/legal-tasks/{task['id']}"
    assert (
        client.patch(
            url, json={"revision": 0, "deadline": calculation}, headers=headers["another-lawyer"]
        ).status_code
        == 403
    )
    assert (
        client.patch(
            url,
            json={"revision": 0, "deadline": {**calculation, "received_on": "2026-10-15"}},
            headers=headers["lawyer"],
        ).status_code
        == 200
    )
    assert app.state.store.get(ids[0])["audit"][-1]["payload"]["actor"] == "lawyer"


def test_bulk_operations_are_owner_bound_and_operator_admin_only(product):
    app, _, client, ids, headers = product
    body = {
        "selections": [{"document_id": ids[0], "task_id": None, "revision": None}],
        "create_missing": True,
        "assignee": "lawyer",
    }
    assert client.post("/api/legal-bulk/preview", json=body, headers=headers["lawyer"]).status_code == 403
    assert client.post("/api/legal-bulk/preview", json=body).status_code == 401
    created = client.post("/api/legal-bulk/preview", json=body, headers=headers["operator"])
    assert created.status_code == 200
    plan = created.json()
    url = f"/api/legal-bulk/{plan['id']}"
    assert client.get(url, headers=headers["lawyer"]).status_code == 403
    assert client.get(url, headers=headers["admin"]).status_code == 404
    assert client.post(url + "/apply", headers=headers["admin"]).status_code == 404
    result = client.post(url + "/apply", headers=headers["operator"])
    assert result.status_code == 200 and result.json()["applied"] == 1
    assert app.state.store.get(ids[0])["audit"][-1]["payload"]["actor"] == "operator"
