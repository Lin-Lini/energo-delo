import time

from app.config import Settings
from app.domain import ExtractedField, ExtractionResult
from app.mail import MailService
from app.main import create_app
from app.pipeline import Worker
from app.store import Store
from fastapi.testclient import TestClient


def test_paginated_registry_filters_and_stable_pages(tmp_path):
    config = Settings(runtime_dir=tmp_path, model_provider="local")
    app = create_app(config, run_worker=False)
    store = app.state.store
    batch = store.create_batch()
    for n in range(35):
        doc_id, _ = store.add_document(f"ПРИКАЗ_{n:02}.pdf", tmp_path / f"{n}.pdf", str(n), batch)
        store.finish(
            doc_id,
            ExtractionResult(
                table="ocr",
                document_type="court_order",
                fields={"фио": ExtractedField(value=f"Должник {n}")},
            ),
        )
    with TestClient(app, base_url="http://127.0.0.1") as client:
        first = client.get("/api/documents?page=1&page_size=10").json()
        second = client.get("/api/documents?page=2&page_size=10").json()
        assert first["total"] == second["total"] == 35
        assert len(first["items"]) == len(second["items"]) == 10
        assert not {doc["id"] for doc in first["items"]} & {doc["id"] for doc in second["items"]}
        assert "result" not in first["items"][0] and "summary_json" not in first["items"][0]
        found = client.get("/api/documents?page=1&query=приказ_01&status=review").json()
        assert found["total"] == 1
        assert found["items"][0]["filename"] == "ПРИКАЗ_01.pdf"
        assert client.get("/api/documents?page=500&page_size=10").json()["page"] == 4
        assert client.get("/api/documents?page=1&page_size=10000").status_code == 422
        overview = client.get("/api/overview").json()
        assert overview["total"] == overview["processed"] == overview["review"] == 35
        assert overview["by_type"] == {"court_order": 35}
        assert overview["processing"] is False
        selected = first["items"][0]
        detail = client.get(f"/api/documents/{selected['id']}").json()
        assert detail["filename"] == selected["filename"]
        assert detail["result"]["fields"]["фио"]["value"].startswith("Должник")
        assert client.get("/api/evaluation?profile=../../config/secrets.local.toml").status_code == 422
        assert client.get("/api/evaluation?profile=proxy-qwen").status_code == 200


def test_empty_overview_and_pending_lawyer_metadata(tmp_path):
    store = Store(tmp_path)
    assert store.overview_counts()["total"] == 0
    assert store.overview_counts()["processing"] is False
    batch = store.create_batch()
    doc_id, _ = store.add_document("акт.PDF", tmp_path / "акт.PDF", "digest", batch)
    assert store.overview_counts()["processing"] is True
    store.finish(doc_id, ExtractionResult(table="legal", document_type="legal_act", needs_lawyer=True))
    assert store.overview_counts()["pending_lawyer"] == 1
    with store.connect() as db:
        db.execute(
            "INSERT INTO outbox VALUES(?,?,?,?,?,?,?,?)",
            (
                "mail",
                doc_id,
                "2026-10-04",
                "uncertain",
                "demo@example.test",
                "Акт",
                "mail.eml",
                None,
            ),
        )
    assert store.overview_counts()["pending_lawyer"] == 0


def test_legal_route_is_not_a_second_table_review(tmp_path):
    store = Store(tmp_path)
    batch = store.create_batch()
    doc_id, _ = store.add_document("акт.pdf", tmp_path / "акт.pdf", "digest", batch)
    store.finish(doc_id, ExtractionResult(table="legal", document_type="legal_act", needs_lawyer=True))
    original = store.get(doc_id)["result"]
    assert store.get(doc_id)["status"] == "ready"
    assert store.overview_counts()["review"] == 0
    assert store.overview_counts()["pending_lawyer"] == 1
    # Migrate the old duplicate queue flag without changing the document or mailing it.
    with store.connect() as db:
        db.execute("UPDATE documents SET status='review' WHERE id=?", (doc_id,))
    restored = Store(tmp_path)
    assert restored.get(doc_id)["status"] == "ready"
    assert restored.get(doc_id)["result"] == original
    assert restored.get(doc_id)["audit"][0]["action"] == "review_policy"
    assert len(Store(tmp_path).get(doc_id)["audit"]) == 1


def test_process_pool_handles_documents_and_failure_without_external_api(tmp_path):
    cfg = Settings(
        runtime_dir=tmp_path / "runtime",
        cache_dir=tmp_path / "cache",
        model_provider="local",
        worker_processes=2,
        auto_mail=False,
    )
    store = Store(cfg.runtime_dir)
    batch = store.create_batch()
    for n in range(3):
        path = tmp_path / f"{n}.xml"
        path.write_text("<OIp><DocType>O_IP_ACT_END_END</DocType><DbtrName>Тестовый</DbtrName></OIp>")
        store.add_document(path.name, path, str(n), batch)
    invalid = tmp_path / "bad.xml"
    invalid.write_text("not xml")
    bad_id, _ = store.add_document(invalid.name, invalid, "bad", batch)
    worker = Worker(store, cfg, MailService(store, cfg))
    worker.start()
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and any(
            d["status"] in {"queued", "processing"} for d in store.list_documents()
        ):
            time.sleep(0.1)
        docs = store.list_documents()
        assert sum(d["status"] == "review" for d in docs) == 3
        assert store.get(bad_id)["status"] == "error"
        assert worker.executor._max_workers == 2
    finally:
        worker.stop()
