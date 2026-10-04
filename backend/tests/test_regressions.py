"""Regressions for evidence validation, review, export and delivery boundaries."""

import csv
import hashlib
import io
import json
import re
from email import policy
from email.parser import BytesParser
from zipfile import ZipFile

import openpyxl
import pytest
from app.config import Settings
from app.domain import ExtractedField, ExtractionResult, MarkerMatch, PageText
from app.export import export_xlsx, safe_cell
from app.mail import MailService
from app.main import create_app
from app.model import supported
from app.pdf_reader import render_page
from app.pipeline import Worker
from app.store import Store
from fastapi.testclient import TestClient


@pytest.fixture
def config(tmp_path):
    return Settings(
        _env_file=None,
        runtime_dir=tmp_path / "runtime",
        cache_dir=tmp_path / "cache",
        model_provider="local",
        mail_mode="local",
        auto_mail=True,
    )


def register(store, tmp_path, filename="sample.pdf"):
    source = tmp_path / "original.pdf"
    source.write_bytes(b"%PDF-immutable-original")
    doc_id, _ = store.add_document(
        filename, source, hashlib.sha256(source.read_bytes()).hexdigest(), store.create_batch()
    )
    return doc_id, source


def legal_result():
    return ExtractionResult(
        document_type="legal_act",
        table="legal",
        needs_lawyer=True,
        pages=[PageText(number=1, text="ОПРЕДЕЛЕНИЕ. Судебный приказ отменить.")],
        markers=[
            MarkerMatch(
                marker_id=2, phrase="судебный приказ отменить", quote="Судебный приказ отменить", page=1
            )
        ],
    )


@pytest.mark.parametrize(
    ("candidate", "quote"),
    [
        (500, "Сумма 1500 рублей"),
        (0, "Остаток 200 рублей"),
        ("00123", "ИНН 001234567890"),
        (500, "Сумма -500 рублей"),
        (500, "Сумма 15.500 рублей"),
    ],
)
def test_model_cannot_ground_number_in_substring(candidate, quote):
    assert not supported(candidate, quote)


@pytest.mark.parametrize(
    ("candidate", "quote"),
    [(1500.25, "Сумма 1 500,25 рублей"), (0, "Пени 0 рублей"), ("001234567890", "ИНН 001234567890")],
)
def test_model_still_accepts_complete_numbers_and_leading_zero_identifier(candidate, quote):
    assert supported(candidate, quote)


def test_concurrent_corrections_do_not_lose_other_reviewers_edit(config, tmp_path):
    app = create_app(config, run_worker=False)
    doc_id, _ = register(app.state.store, tmp_path)
    app.state.store.finish(doc_id, period_result())
    with TestClient(app, base_url="http://127.0.0.1") as client:
        before = client.get(f"/api/documents/{doc_id}").json()
        first = client.patch(
            f"/api/documents/{doc_id}",
            json={
                "revision": before["revision"],
                "updates": {"rub_deb": 600},
            },
        )
        assert first.status_code == 200
        assert first.json()["revision"] == before["revision"] + 1
        stale = client.patch(
            f"/api/documents/{doc_id}",
            json={
                "revision": before["revision"],
                "updates": {"rub_deb": 700},
            },
        )
        assert stale.status_code == 409
        saved = client.get(f"/api/documents/{doc_id}").json()
        assert saved["result"]["fields"]["rub_deb"]["value"] == 600
        assert len(saved["audit"]) == 1
        assert client.patch(f"/api/documents/{doc_id}", json={"updates": {}}).status_code == 422


def test_local_host_guard_and_private_cache(config):
    with TestClient(create_app(config, run_worker=False), base_url="http://127.0.0.1") as client:
        assert client.get("/api/documents", headers={"host": "attacker.example"}).status_code == 400
        assert client.get("/api/documents", headers={"origin": "https://attacker.example"}).status_code == 403
        response = client.get("/api/documents")
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["referrer-policy"] == "no-referrer"


def test_render_rejects_oversized_page_before_allocating_image(tmp_path):
    import pymupdf

    path = tmp_path / "oversized.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page(width=50000, height=50000)
        pdf.save(path)
    with pytest.raises(ValueError, match="размер"):
        render_page(path, 1)


@pytest.mark.parametrize("format", ["xlsx", "csv"])
def test_export_api_keeps_failed_documents_in_quality_report(config, tmp_path, format):
    app = create_app(config, run_worker=False)
    store = app.state.store
    doc_id, _ = register(store, tmp_path, "broken.pdf")
    store.fail(doc_id, "Повреждённый PDF: текст не извлечён")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.get("/api/export", params={"format": format})
    assert response.status_code == 200
    if format == "xlsx":
        book = openpyxl.load_workbook(io.BytesIO(response.content))
        rows = list(book["Контроль качества"].values)
    else:
        with ZipFile(io.BytesIO(response.content)) as archive:
            rows = list(csv.reader(io.StringIO(archive.read("quality.csv").decode("utf-8-sig"))))
    assert any(
        row[0] == "broken.pdf" and row[2] == "ошибка" and "Повреждённый PDF" in row[3] for row in rows[1:]
    )


def period_result():
    fields = {
        "date_start": ExtractedField(value="2026-01-01", status="extracted", confidence=1),
        "date_end": ExtractedField(value="2026-01-31", status="extracted", confidence=1),
        "rub_deb": ExtractedField(value=500.0, status="extracted", confidence=1),
    }
    return ExtractionResult(
        document_type="fssp",
        table="xml",
        fields=fields,
        pages=[PageText(number=1, method="xml", text="source")],
    )


def test_review_cannot_confirm_reversed_period_or_partially_save_rejected_edit(config, tmp_path):
    app = create_app(config, run_worker=False)
    store = app.state.store
    doc_id, _ = register(store, tmp_path)
    store.finish(doc_id, period_result())
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.patch(
            f"/api/documents/{doc_id}",
            json={"revision": 0, "updates": {"date_start": "2026-02-01"}, "reviewed": True},
        )
        assert response.status_code == 422
        saved = client.get(f"/api/documents/{doc_id}").json()
        assert saved["result"]["fields"]["date_start"]["value"] == "2026-01-01"
        assert saved["audit"] == []
        assert not saved["reviewed"]


def test_unconfirmed_reversed_period_remains_visible_for_correction(config, tmp_path):
    app = create_app(config, run_worker=False)
    doc_id, _ = register(app.state.store, tmp_path)
    app.state.store.finish(doc_id, period_result())
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.patch(
            f"/api/documents/{doc_id}",
            json={"revision": 0, "updates": {"date_start": "2026-02-01"}, "reviewed": False},
        )
    assert response.status_code == 200
    saved = response.json()
    assert saved["status"] == "review"
    assert any(issue["code"] == "reversed_period" for issue in saved["result"]["issues"])
    assert saved["result"]["fields"]["date_start"]["status"] == "uncertain"


def test_cleared_value_is_missing_and_audit_retains_previous_value(config, tmp_path):
    app = create_app(config, run_worker=False)
    doc_id, _ = register(app.state.store, tmp_path)
    app.state.store.finish(doc_id, period_result())
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.patch(f"/api/documents/{doc_id}", json={"revision": 0, "updates": {"rub_deb": ""}})
    assert response.status_code == 200
    saved = response.json()
    field = saved["result"]["fields"]["rub_deb"]
    assert field["value"] is None
    assert field["status"] == "missing"
    assert field["confidence"] == 0
    assert saved["audit"][0]["payload"]["rub_deb"]["before"]["value"] == 500


@pytest.mark.parametrize("value", ["\x00=SUM(1,2)", "\x0b\t=1+1", "\x0c+CMD", "\x01@SUM(A1:A2)"])
def test_safe_cell_strips_controls_before_formula_protection(value):
    sanitized = safe_cell(value)
    assert sanitized.startswith("'")
    assert not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", sanitized)


def test_control_characters_in_user_correction_do_not_break_xlsx_serialization():
    result = ExtractionResult(
        document_type="court_order",
        table="ocr",
        fields={"фио": ExtractedField(value="Иванов\x00 Иван\x0b Иванович", status="corrected")},
    )
    book = openpyxl.load_workbook(
        io.BytesIO(export_xlsx([{"filename": "x.pdf", "result": result.model_dump()}]))
    )
    names = [cell.value for row in book["Судебные документы"].iter_rows(min_row=2) for cell in row]
    assert "Иванов Иван Иванович" in names


def test_mail_sanitizes_filename_in_subject_and_attachment_headers(config, tmp_path, monkeypatch):
    store = Store(config.runtime_dir)
    doc_id, source = register(store, tmp_path, "court\r\nBcc: injected@example.test\x00.pdf")
    store.finish(doc_id, legal_result())
    sent = []

    class CaptureSMTP:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def send_message(self, message):
            sent.append(BytesParser(policy=policy.default).parsebytes(message.as_bytes()))

    monkeypatch.setattr("app.mail.smtplib.SMTP", CaptureSMTP)
    summary = MailService(store, config).send([doc_id])
    assert summary["sent"] == 1
    assert len(sent) == 1 and sent[0]["Bcc"] is None
    assert not re.search(r"[\x00-\x1f]", str(sent[0]["Subject"]))
    attachment = list(sent[0].iter_attachments())[0]
    assert not re.search(r"[\x00-\x1f]", attachment.get_filename())
    assert attachment.get_payload(decode=True) == source.read_bytes()


def test_smtp_refusal_records_failed_outbox_without_losing_extraction(config, tmp_path, monkeypatch):
    store = Store(config.runtime_dir)
    doc_id, source = register(store, tmp_path)
    extracted = legal_result()
    monkeypatch.setattr("app.pipeline.process_file", lambda *args: extracted)

    def refuse(*args, **kwargs):
        raise ConnectionRefusedError("local SMTP unavailable")

    monkeypatch.setattr("app.mail.smtplib.SMTP", refuse)
    mail = MailService(store, config)
    worker = Worker(store, config, mail)
    original_send = mail.send

    def send_and_stop(document_ids):
        try:
            return original_send(document_ids)
        finally:
            worker.stop_event.set()

    monkeypatch.setattr(mail, "send", send_and_stop)
    worker.run()
    saved = store.get(doc_id)
    assert saved["status"] == "ready" and saved["error"] is None
    assert saved["result"] == json.loads(extracted.model_dump_json())
    outbox = store.list_outbox()
    assert len(outbox) == 1 and outbox[0]["status"] == "failed"
    assert outbox[0]["error"]
    assert source.read_bytes() == b"%PDF-immutable-original"
