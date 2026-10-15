import hashlib
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from app.config import Settings
from app.domain import ExtractedField, ExtractionResult
from app.main import create_app
from fastapi.testclient import TestClient


@pytest.fixture
def recovery(tmp_path):
    users = tmp_path / "users.toml"
    users.write_text(
        "\n".join(
            f'[users.{name}]\nrole="{role}"\ntoken="{name}-synthetic-token-123456789012345"'
            for name, role in [
                ("admin", "admin"),
                ("operator", "operator"),
                ("anna", "lawyer"),
                ("boris", "lawyer"),
            ]
        )
    )
    cfg = Settings(
        runtime_dir=tmp_path / "runtime",
        cache_dir=tmp_path / "cache",
        access_enabled=True,
        access_users_file=users,
        auto_mail=False,
    )
    app = create_app(cfg, run_worker=False)
    docs = []
    for n in range(3):
        source = tmp_path / f"doc-{n}.pdf"
        source.write_bytes(f"synthetic-{n}".encode())
        doc, _ = app.state.store.add_document(
            source.name,
            source,
            hashlib.sha256(source.read_bytes()).hexdigest(),
            app.state.store.create_batch(),
        )
        app.state.store.finish(
            doc,
            ExtractionResult(
                document_type="court_order",
                table="ocr",
                needs_lawyer=True,
                fields={
                    "дело_номер": ExtractedField(value="2-1/2026", status="extracted"),
                    "фио": ExtractedField(value="Учебный должник", status="extracted"),
                },
            ),
        )
        docs.append(doc)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        client.headers["Authorization"] = "Bearer admin-synthetic-token-123456789012345"
        yield client, app, docs, cfg


def create(client, **changes):
    payload = {
        "request_id": uuid.uuid4().hex,
        "title": "Учебное взыскание",
        "company": "Учебная компания",
        "company_role": "creditor",
        "owner": "anna",
        **changes,
    }
    response = client.post("/api/recoveries", json=payload)
    assert response.status_code == 201, response.text
    return client.get("/api/recoveries/" + response.json()["id"]).json()


def attach(client, matter, doc, **changes):
    response = client.put(
        f"/api/recoveries/{matter['id']}/documents/{doc}",
        json={"revision": matter["revision"], "document_revision": 0, "confirmed": True, **changes},
    )
    assert response.status_code == 200, response.text
    return client.get("/api/recoveries/" + matter["id"]).json()


def proceeding(client, matter, **changes):
    response = client.post(
        f"/api/recoveries/{matter['id']}/proceedings",
        json={
            "revision": matter["revision"],
            "kind": "court",
            "number": "2-1/2026",
            "authority": "Учебный суд",
            **changes,
        },
    )
    assert response.status_code == 200, response.text
    return client.get("/api/recoveries/" + matter["id"]).json()


def test_create_seed_is_atomic_idempotent_and_preserves_extraction(recovery):
    client, app, docs, _ = recovery
    before = app.state.store.get(docs[0])
    key = uuid.uuid4().hex
    matter = create(
        client, request_id=key, document_id=docs[0], document_revision=0, confirmed=True, account="000123"
    )
    replay = create(
        client, request_id=key, document_id=docs[0], document_revision=0, confirmed=True, account="000123"
    )
    assert matter == replay and matter["account"] == "000123"
    assert len(matter["documents"]) == 1 and matter["summary"]["documents"] == 1
    assert app.state.store.get(docs[0]) == before
    assert len(client.get("/api/recoveries").json()["items"]) == 1
    response = client.post(
        "/api/recoveries",
        json={
            "request_id": key,
            "title": "Другой заголовок",
            "company": "Компания",
            "company_role": "creditor",
        },
    )
    assert response.status_code == 409


def test_no_automatic_grouping_or_financial_sum(recovery):
    client, _, docs, _ = recovery
    matter = create(client)
    matter = attach(client, matter, docs[0])
    assert [d["document"]["id"] for d in matter["documents"]] == [docs[0]]
    assert "balance" not in matter and matter["summary"]["court"] == 0
    assert client.get("/api/recoveries", params={"document_id": docs[1]}).json()["total"] == 0
    second = attach(client, create(client), docs[0])
    assert second["id"] != matter["id"]
    assert client.get("/api/recoveries", params={"document_id": docs[0]}).json()["total"] == 2


def test_case_identity_includes_authority_and_ip_can_reference_court(recovery):
    client, _, _, _ = recovery
    matter = proceeding(client, create(client))
    court = matter["proceedings"][0]["id"]
    response = client.post(
        f"/api/recoveries/{matter['id']}/proceedings",
        json={
            "revision": matter["revision"],
            "kind": "court",
            "number": "2-1/2026",
            "authority": "УЧЕБНЫЙ СУД",
        },
    )
    assert response.status_code == 409
    matter = proceeding(client, matter, authority="Другой суд")
    matter = proceeding(
        client,
        matter,
        kind="enforcement",
        number="00001/26/12345-ИП",
        authority="Учебный отдел ФССП",
        parent_id=court,
    )
    assert matter["summary"]["court"] == 2 and matter["summary"]["enforcement"] == 1
    assert next(p for p in matter["proceedings"] if p["kind"] == "enforcement")["parent_id"] == court
    assert client.get("/api/recoveries", params={"query": "00001/26"}).json()["total"] == 1


def test_cross_matter_ids_and_cycles_rejected(recovery):
    client, _, docs, _ = recovery
    a = proceeding(client, create(client))
    b = proceeding(client, create(client), authority="Другой суд")
    response = client.put(
        f"/api/recoveries/{a['id']}/documents/{docs[0]}",
        json={
            "revision": a["revision"],
            "document_revision": 0,
            "confirmed": True,
            "proceeding_id": b["proceedings"][0]["id"],
        },
    )
    assert response.status_code == 422
    court = a["proceedings"][0]
    response = client.put(
        f"/api/recoveries/{a['id']}/proceedings/{court['id']}",
        json={
            "revision": a["revision"],
            "kind": "court",
            "number": court["number"],
            "authority": court["authority"],
            "parent_id": court["id"],
        },
    )
    assert response.status_code == 422
    response = client.put(
        f"/api/recoveries/{a['id']}/proceedings/{b['proceedings'][0]['id']}",
        json={"revision": a["revision"], "kind": "court", "number": "new", "authority": "Тот же суд"},
    )
    assert response.status_code == 422
    assert not client.get("/api/recoveries/" + a["id"]).json()["documents"]


def test_source_versions_confirmations_and_unlink_keep_tasks(recovery):
    client, app, docs, _ = recovery
    matter = attach(client, create(client), docs[0])
    matter = proceeding(
        client, matter, source_document_id=docs[0], source_document_revision=0, source_confirmed=True
    )
    response = client.request(
        "DELETE", f"/api/recoveries/{matter['id']}/documents/{docs[0]}", json={"revision": matter["revision"]}
    )
    assert response.status_code == 409
    result = client.patch(
        "/api/documents/" + docs[0], json={"revision": 0, "updates": {"дело_номер": "2-2/2026"}}
    )
    assert result.status_code == 200
    changed = client.get("/api/recoveries/" + matter["id"]).json()
    assert changed["documents"][0]["source_changed"] and changed["proceedings"][0]["source_changed"]
    p = changed["proceedings"][0]
    response = client.put(
        f"/api/recoveries/{matter['id']}/proceedings/{p['id']}",
        json={
            "revision": matter["revision"],
            "kind": p["kind"],
            "number": p["number"],
            "authority": p["authority"],
            "source_document_id": docs[0],
            "source_document_revision": 0,
            "source_confirmed": True,
        },
    )
    assert response.status_code == 409
    assert app.state.store.get(docs[0])["revision"] == 1


def test_existing_tasks_are_live_and_detach_keeps_task(recovery):
    client, _, docs, _ = recovery
    matter = attach(client, create(client), docs[0])
    task = client.post(
        "/api/legal-tasks",
        json={
            "document_id": docs[0],
            "assignee": "anna",
            "title": "Проверить возражения",
            "due_at": "2026-01-01T12:00:00+03:00",
        },
    ).json()
    data = client.get("/api/recoveries/" + matter["id"]).json()
    assert data["tasks"][0]["id"] == task["id"] and data["summary"]["overdue"] == 1
    assert data["deadlines"][0]["origin"] == "task"
    client.patch(
        "/api/legal-tasks/" + task["id"],
        json={"revision": task["revision"], "status": "completed", "resolution": "Проверено"},
    )
    data = client.get("/api/recoveries/" + matter["id"]).json()
    assert (
        data["tasks"][0]["status"] == "completed"
        and data["summary"]["open_actions"] == 0
        and data["deadlines"] == []
    )
    detached = client.request(
        "DELETE", f"/api/recoveries/{matter['id']}/documents/{docs[0]}", json={"revision": data["revision"]}
    )
    assert detached.status_code == 200
    assert client.get("/api/legal-tasks").json()[0]["status"] == "completed"


def test_next_actions_require_assignment_and_completion_reason(recovery):
    client, _, _, _ = recovery
    matter = create(client)
    url = f"/api/recoveries/{matter['id']}/actions"
    body = {
        "revision": matter["revision"],
        "title": "Запросить материалы",
        "assignee": "anna",
        "due_at": "2026-01-02T10:00:00+03:00",
        "due_note": "Рабочий план",
    }
    assert client.post(url, json=body).status_code == 200
    data = client.get("/api/recoveries/" + matter["id"]).json()
    action = data["actions"][0]
    assert data["summary"]["overdue"] == 1 and data["deadlines"][0]["origin"] == "action"
    body |= {"revision": data["revision"], "status": "completed"}
    assert client.put(url + "/" + action["id"], json=body).status_code == 422
    body["resolution"] = "Ответ получен"
    assert client.put(url + "/" + action["id"], json=body).status_code == 200
    data = client.get("/api/recoveries/" + matter["id"]).json()
    assert data["summary"]["open_actions"] == 0 and data["deadlines"] == []


@pytest.mark.parametrize(
    "endpoint,payload",
    [
        ("/actions", {"title": "Проверить сведения"}),
        ("/proceedings", {"kind": "court", "number": "123", "authority": "Суд"}),
        (
            "",
            {
                "title": "Изменённое взыскание",
                "company": "Компания",
                "company_role": "debtor",
                "owner": "anna",
            },
        ),
    ],
)
def test_stale_aggregate_revision_rejects_all_edits(recovery, endpoint, payload):
    client, _, _, _ = recovery
    matter = create(client)
    method = "PUT" if not endpoint else "POST"
    response = client.request(
        method, "/api/recoveries/" + matter["id"] + endpoint, json={"revision": 0, **payload}
    )
    assert response.status_code == 409
    assert client.get("/api/recoveries/" + matter["id"]).json() == matter


def test_parallel_mutations_have_one_winner(recovery):
    client, _, _, _ = recovery
    matter = create(client)
    body = {"revision": matter["revision"], "kind": "court", "number": "123", "authority": "Первый суд"}
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(
                lambda n: (
                    client.post(
                        f"/api/recoveries/{matter['id']}/proceedings", json=body | {"authority": f"Суд {n}"}
                    ).status_code
                ),
                [1, 2],
            )
        )
    assert sorted(responses) == [200, 409]
    assert len(client.get("/api/recoveries/" + matter["id"]).json()["proceedings"]) == 1


def test_roles_and_owner_cannot_be_forged(recovery):
    client, _, _, _ = recovery
    matter = create(client)
    client.headers.clear()
    assert client.get("/api/recoveries").status_code == 401
    client.headers["Authorization"] = "Bearer boris-synthetic-token-123456789012345"
    response = client.post(
        f"/api/recoveries/{matter['id']}/actions",
        json={"revision": matter["revision"], "title": "Чужое поручение", "assignee": "boris"},
    )
    assert response.status_code == 403
    create(client, owner="boris")
    client.headers["Authorization"] = "Bearer anna-synthetic-token-123456789012345"
    response = client.post(
        f"/api/recoveries/{matter['id']}/actions",
        json={"revision": matter["revision"], "title": "Проверить сведения", "assignee": "anna"},
    )
    assert response.status_code == 200
    data = client.get("/api/recoveries/" + matter["id"]).json()
    action = data["actions"][0]
    client.headers["Authorization"] = "Bearer operator-synthetic-token-123456789012345"
    response = client.put(
        f"/api/recoveries/{matter['id']}/actions/{action['id']}",
        json={
            "revision": data["revision"],
            "title": action["title"],
            "assignee": "anna",
            "status": "completed",
            "resolution": "Готово",
        },
    )
    assert response.status_code == 403


def test_restart_preserves_membership_and_audit(recovery):
    client, _, docs, cfg = recovery
    matter = attach(client, create(client), docs[0])
    with TestClient(
        create_app(cfg, run_worker=False), base_url="http://127.0.0.1", headers=dict(client.headers)
    ) as restarted:
        assert restarted.get("/api/recoveries/" + matter["id"]).json() == matter
        result = restarted.get(
            "/api/recoveries", params={"query": "УЧЕБНАЯ", "page_size": 1, "page": 999}
        ).json()
        assert result["total"] == 1 and result["page"] == 1


def test_unconfirmed_or_stale_seed_rolls_back_creation(recovery):
    client, _, docs, _ = recovery
    for confirmed, revision, code in [(False, 0, 422), (True, 99, 409)]:
        r = client.post(
            "/api/recoveries",
            json={
                "request_id": uuid.uuid4().hex,
                "title": "Взыскание",
                "company": "Компания",
                "company_role": "creditor",
                "document_id": docs[0],
                "document_revision": revision,
                "confirmed": confirmed,
            },
        )
        assert r.status_code == code
    assert client.get("/api/recoveries").json()["total"] == 0


def test_existing_calculation_snapshot_is_reused_unchanged(recovery):
    client, _, docs, _ = recovery
    matter = attach(client, create(client), docs[0])
    task = client.post(
        "/api/legal-tasks",
        json={
            "document_id": docs[0],
            "assignee": "anna",
            "deadline": {
                "rule_id": "gpk_order_objection",
                "received_on": "2026-10-14",
                "timezone": "Europe/Moscow",
                "receipt_note": "Учебное уведомление, страница 1",
                "confirmed": True,
            },
        },
    ).json()
    data = client.get("/api/recoveries/" + matter["id"]).json()
    assert data["deadlines"][0]["deadline_calculation"] == task["deadline_calculation"]
    assert data["deadlines"][0]["due_at"] == task["due_at"]
    assert data["tasks"][0]["id"] == task["id"]
