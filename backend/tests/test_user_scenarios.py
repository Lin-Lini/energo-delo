"""User-facing failures, concurrent requests and delivery recovery."""

import hashlib
import smtplib
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from email import policy
from email.parser import BytesParser

import pytest
from app.config import Settings
from app.domain import ExtractionResult, MarkerMatch
from app.mail import MailService
from app.main import create_app
from fastapi.testclient import TestClient


@pytest.fixture
def application(tmp_path):
    config = Settings(
        _env_file=None,
        runtime_dir=tmp_path / "runtime",
        cache_dir=tmp_path / "cache",
        model_provider="local",
        auto_mail=False,
    )
    return create_app(config, run_worker=False), config


def add_legal_document(app, config, processed=True):
    source = config.runtime_dir / "original.pdf"
    source.write_bytes(b"%PDF-1.4\nlocal test attachment\n%%EOF")
    store = app.state.store
    doc_id, _ = store.add_document(
        source.name,
        source,
        hashlib.sha256(source.read_bytes()).hexdigest(),
        store.create_batch(),
    )
    if processed:
        store.finish(
            doc_id,
            ExtractionResult(
                document_type="legal_act",
                table="legal",
                needs_lawyer=True,
                markers=[MarkerMatch(marker_id=6, phrase="в иске отказать", quote="в иске отказать", page=1)],
            ),
        )
    return doc_id, source


def test_parallel_duplicate_uploads_keep_one_readable_original(application):
    app, _ = application
    body = b"<OIp><DocType>O_IP_ACT_END_END</DocType><IpNo>0001</IpNo></OIp>"
    start = threading.Barrier(8)
    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False) as client:

        def upload(index):
            start.wait(timeout=10)
            return client.post("/api/batches", files={"files": (f"copy-{index}.xml", body)})

        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(upload, range(8)))
        assert [r.status_code for r in responses] == [202] * 8
        assert sum(r.json()["added"] for r in responses) == 1
        assert sum(r.json()["duplicates"] for r in responses) == 7
        documents = client.get("/api/documents").json()
        assert len(documents) == 1
        assert client.get(f"/api/documents/{documents[0]['id']}/file").content == body
        assert len(client.get("/api/batches").json()) == 8


def test_storage_failure_rolls_back_entire_upload_batch(application):
    app, config = application
    with app.state.store.connect() as db:
        db.executescript("""
            CREATE TRIGGER reject_document BEFORE INSERT ON documents
            WHEN NEW.filename='reject.xml'
            BEGIN SELECT RAISE(ABORT, 'simulated storage failure'); END;
        """)
    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
        response = client.post(
            "/api/batches",
            files=[("files", ("first.xml", b"<first/>")), ("files", ("reject.xml", b"<reject/>"))],
        )
        assert response.status_code >= 500
        assert client.get("/api/documents").json() == []
        assert client.get("/api/batches").json() == []
    assert not list((config.runtime_dir / "uploads").rglob("*.xml"))


@pytest.mark.parametrize("page", ["0", "-1", "9223372036854775808", "abc"])
def test_invalid_pagination_returns_validation_error(application, page):
    app, _ = application
    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
        assert client.get("/api/documents", params={"page": page}).status_code == 422


def test_two_retries_cannot_queue_the_same_document_twice(application, monkeypatch):
    app, config = application
    doc_id, _ = add_legal_document(app, config, processed=False)
    store = app.state.store
    store.fail(doc_id, "Previous attempt failed")
    original_get = store.get
    start = threading.Barrier(2)

    def simultaneous_read(document_id):
        row = original_get(document_id)
        start.wait(timeout=10)
        return row

    monkeypatch.setattr(store, "get", simultaneous_read)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: client.post(f"/api/documents/{doc_id}/retry"), range(2)))
    assert sorted(r.status_code for r in responses) == [202, 409]


def test_retry_with_a_previous_result_preserves_human_corrections(application):
    app, config = application
    doc_id, _ = add_legal_document(app, config)
    store = app.state.store
    result = ExtractionResult.model_validate(store.get(doc_id)["result"])
    store.update(doc_id, result, {}, True, 0)
    store.fail(doc_id, "Previous attempt failed")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.post(f"/api/documents/{doc_id}/retry").status_code == 409
        document = client.get(f"/api/documents/{doc_id}").json()
        assert document["reviewed"] is True and document["revision"] == 1
        assert document["result"] == result.model_dump(mode="json")


def test_missing_original_is_reported_without_losing_the_document(application):
    app, config = application
    doc_id, source = add_legal_document(app, config)
    source.unlink()
    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
        assert client.get(f"/api/documents/{doc_id}").status_code == 200
        assert client.get(f"/api/documents/{doc_id}/file").status_code == 404
        assert client.get(f"/api/documents/{doc_id}/pages/1").status_code == 404
        response = client.post("/api/outbox/send", json={"document_ids": [doc_id]})
        assert response.status_code == 200
        assert response.json()["sent"] == 0 and response.json()["errors"]
        outbox = client.get("/api/outbox").json()
        assert len(outbox) == 1 and outbox[0]["status"] == "failed"
        assert client.get(f"/api/outbox/{outbox[0]['id']}/file").status_code == 404
        assert client.get(f"/api/documents/{doc_id}").json()["status"] == "ready"


def test_failed_delivery_retry_records_the_actual_recipient(application, monkeypatch):
    app, config = application
    doc_id, _ = add_legal_document(app, config)
    mail = app.state.mail
    messages = []

    class AcceptedSmtp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def send_message(self, message):
            messages.append(message)

    def refused(*args, **kwargs):
        raise ConnectionRefusedError

    monkeypatch.setattr("app.mail.smtplib.SMTP", refused)
    assert mail.send([doc_id])["errors"]
    config.mail_to = "responsible@demo.local"
    monkeypatch.setattr("app.mail.smtplib.SMTP", lambda *a, **kw: AcceptedSmtp())
    assert mail.send([doc_id])["sent"] == 1
    outbox = app.state.store.list_outbox()
    assert outbox[0]["to"] == messages[0]["To"] == config.mail_to


def test_two_mail_services_deliver_one_original(application):
    app, config = application
    doc_id, source = add_legal_document(app, config)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        config.smtp_port = sock.getsockname()[1]
    services = [MailService(app.state.store, config), MailService(app.state.store, config)]
    start = threading.Barrier(2)
    services[0].start()
    try:

        def send(service):
            start.wait(timeout=10)
            return service.send([doc_id])

        with ThreadPoolExecutor(max_workers=2) as pool:
            summaries = list(pool.map(send, services))
        assert sum(item["sent"] for item in summaries) == 1
        assert sum(item["skipped"] for item in summaries) == 1
        mails = list((config.runtime_dir / "mailbox").glob("*.eml"))
        assert len(mails) == 1
        message = BytesParser(policy=policy.default).parsebytes(mails[0].read_bytes())
        assert next(message.iter_attachments()).get_payload(decode=True) == source.read_bytes()
    finally:
        services[0].stop()


def test_smtp_credentials_are_not_serialized_or_printed(application):
    _, config = application
    config.smtp_password = "synthetic-password-for-this-test"
    assert config.smtp_password not in repr(config)
    assert "smtp_password" not in config.model_dump()


def test_modified_original_cannot_be_sent_as_the_original_attachment(application, monkeypatch):
    app, config = application
    doc_id, source = add_legal_document(app, config)
    source.write_bytes(b"changed attachment")

    def unexpected_smtp(*args, **kwargs):
        raise AssertionError("A changed original must not reach SMTP")

    monkeypatch.setattr("app.mail.smtplib.SMTP", unexpected_smtp)
    result = app.state.mail.send([doc_id])
    assert result["sent"] == 0 and len(result["errors"]) == 1
    assert app.state.store.list_outbox()[0]["status"] == "failed"


@pytest.mark.parametrize(
    ("failure", "stage", "status"),
    [
        (TimeoutError(), "connect", "failed"),
        (smtplib.SMTPDataError(452, b"temporary refusal"), "data", "failed"),
        (smtplib.SMTPServerDisconnected(), "data", "uncertain"),
        (smtplib.SMTPServerDisconnected(), "quit", "local"),
    ],
)
def test_smtp_delivery_outcomes_allow_only_safe_retries(application, monkeypatch, failure, stage, status):
    app, config = application
    doc_id, _ = add_legal_document(app, config)
    calls = []

    class Smtp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            if stage == "quit":
                raise failure

        def send_message(self, message):
            calls.append(message)
            if stage == "data":
                raise failure

    def connect(*args, **kwargs):
        if stage == "connect":
            raise failure
        return Smtp()

    monkeypatch.setattr("app.mail.smtplib.SMTP", connect)
    first = app.state.mail.send([doc_id])
    assert app.state.store.list_outbox()[0]["status"] == status
    assert first["sent"] == int(status == "local")
    second = app.state.mail.send([doc_id])
    assert second["skipped"] == int(status in {"local", "uncertain"})


def test_duplicate_cleanup_failure_does_not_remove_registered_originals(application, monkeypatch):
    from pathlib import Path

    app, _ = application
    original_unlink = Path.unlink

    def failed_cleanup(path, *args, **kwargs):
        if path.suffix == ".xml" and "uploads" in path.parts:
            raise PermissionError("simulated cleanup failure")
        return original_unlink(path, *args, **kwargs)

    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
        assert client.post("/api/batches", files={"files": ("old.xml", b"<old/>")}).status_code == 202
        monkeypatch.setattr(Path, "unlink", failed_cleanup)
        response = client.post(
            "/api/batches",
            files=[("files", ("new.xml", b"<new/>")), ("files", ("old.xml", b"<old/>"))],
        )
        assert response.status_code == 202 and response.json()["added"] == 1
        documents = client.get("/api/documents").json()
        new = next(doc for doc in documents if doc["filename"] == "new.xml")
        assert client.get(f"/api/documents/{new['id']}/file").content == b"<new/>"


def test_empty_batch_does_not_appear_as_unfinished_work(application):
    app, _ = application
    app.state.store.create_batch()
    with TestClient(app, base_url="http://127.0.0.1") as client:
        batch = client.get("/api/batches").json()[0]
        assert batch["total"] == batch["done"] == 0
        assert batch["status"] == "complete"


def test_xml_original_is_downloaded_without_executing_active_content(application):
    app, _ = application
    xml = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.post("/api/batches", files={"files": ("example.XML", xml)}).status_code == 202
        doc_id = client.get("/api/documents").json()[0]["id"]
        response = client.get(f"/api/documents/{doc_id}/file")
        assert response.content == xml
        assert response.headers["content-disposition"].startswith("attachment;")
        assert "sandbox" in response.headers["content-security-policy"]


@pytest.mark.parametrize(
    ("filename", "body", "expected"),
    [("empty.xml", b"", 422), ("wrong.zip", b"archive", 415), ("large.xml", b"x" * 65, 413)],
)
def test_rejected_batch_keeps_no_partial_upload(application, filename, body, expected):
    app, config = application
    config.max_file_bytes = 64
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.post(
            "/api/batches", files=[("files", ("good.xml", b"<good/>")), ("files", (filename, body))]
        )
        assert response.status_code == expected
        assert client.get("/api/documents").json() == []
        assert client.get("/api/batches").json() == []
    assert not list((config.runtime_dir / "uploads").rglob("*.xml"))


def test_demo_import_is_idempotent_and_tracks_both_batches(application):
    app, _ = application
    with TestClient(app, base_url="http://127.0.0.1") as client:
        first = client.post("/api/batches/demo").json()
        second = client.post("/api/batches/demo").json()
        assert first["total"] == first["added"] == second["duplicates"] == 76
        assert first["duplicates"] == second["added"] == 0
        assert client.get("/api/overview").json()["total"] == 76
        batches = client.get("/api/batches").json()
        assert len(batches) == 2 and all(batch["total"] == 76 for batch in batches)
