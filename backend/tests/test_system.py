import hashlib
import io
import json
import socket
from email import policy
from email.parser import BytesParser
from zipfile import ZipFile

import httpx
import openpyxl
import pymupdf
import pytest
from app.config import ROOT, Settings
from app.domain import ExtractedField, ExtractionResult, MarkerMatch, PageText
from app.export import export_csv_zip, export_xlsx
from app.mail import MailService
from app.main import create_app
from app.model import ModelAdapter
from app.pdf_reader import read_pdf
from app.pipeline import process_file
from app.store import Store
from fastapi.testclient import TestClient


def config(tmp_path):
    return Settings(runtime_dir=tmp_path / "runtime", cache_dir=tmp_path / "cache", model_provider="local")


def xml_body():
    return b"<OIp><DocType>O_IP_ACT_END_END</DocType><IpNo>001/00/001-IP</IpNo></OIp>"


def test_upload_duplicates_bad_formats_and_origins(tmp_path):
    app = create_app(config(tmp_path), run_worker=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.post("/api/batches", files={"files": ("bad.exe", b"x")}).status_code == 415
        assert client.post("/api/batches", files={"files": ("empty.pdf", b"")}).status_code == 422
        one = client.post("/api/batches", files={"files": ("../../a.xml", xml_body())})
        assert one.status_code == 202
        again = client.post("/api/batches", files={"files": ("renamed.xml", xml_body())})
        assert again.json()["duplicates"] == 1
        docs = client.get("/api/documents").json()
        assert len(docs) == 1 and docs[0]["filename"] == "a.xml"
        assert client.get("/api/documents/not-an-id").status_code == 404
        assert client.post("/api/batches/demo", headers={"Origin": "https://hostile.test"}).status_code == 403
        assert client.get("/api/settings").json().get("model_api_key") is None


def test_corrections_validation_audit_and_original(tmp_path):
    cfg = config(tmp_path)
    app = create_app(cfg, run_worker=False)
    store = app.state.store
    path = tmp_path / "test.xml"
    path.write_bytes(xml_body())
    batch = store.create_batch()
    doc_id, _ = store.add_document("test.xml", path, "unique", batch)
    result = ExtractionResult(
        document_type="fssp",
        table="xml",
        fields={
            "rub_deb": ExtractedField(value=12.3, status="extracted", confidence=1),
            "DocDate": ExtractedField(),
            "FileName": ExtractedField(value="test.xml"),
        },
    )
    store.finish(doc_id, result)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert (
            client.patch(
                f"/api/documents/{doc_id}", json={"revision": 0, "updates": {"rub_deb": "NaN"}}
            ).status_code
            == 422
        )
        assert (
            client.patch(
                f"/api/documents/{doc_id}", json={"revision": 0, "updates": {"DocDate": "2025-02-30"}}
            ).status_code
            == 422
        )
        assert (
            client.patch(
                f"/api/documents/{doc_id}", json={"revision": 0, "updates": {"FileName": "wrong"}}
            ).status_code
            == 422
        )
        updated = client.patch(
            f"/api/documents/{doc_id}", json={"revision": 0, "updates": {"rub_deb": "0"}, "reviewed": True}
        ).json()
        assert updated["result"]["fields"]["rub_deb"]["value"] == 0
        assert updated["audit"][0]["payload"]["rub_deb"]["before"]["value"] == 12.3
        assert updated["reviewed"] and updated["status"] == "ready"
        assert client.get(f"/api/documents/{doc_id}/file").content == xml_body()


def test_exports_exact_columns_null_zero_strings_and_formula_injection():
    from app.domain import OCR_COLUMNS

    fields = {k: ExtractedField() for k in OCR_COLUMNS}
    for key, value in (
        ("Файл", "x.pdf"),
        ("фио", '=HYPERLINK("evil")'),
        ("паспорт", "0000 000123"),
        ("дз_осн", 0),
    ):
        fields[key] = ExtractedField(value=value)
    result = ExtractionResult(document_type="court_order", table="ocr", fields=fields)
    docs = [{"filename": "x.pdf", "result": result.model_dump_json()}]
    book = openpyxl.load_workbook(io.BytesIO(export_xlsx(docs)))
    sheet = book["Судебные документы"]
    assert [c.value for c in sheet[1]] == OCR_COLUMNS
    assert sheet.cell(2, OCR_COLUMNS.index("паспорт") + 1).value == "0000 000123"
    assert sheet.cell(2, OCR_COLUMNS.index("дз_осн") + 1).value == 0
    assert sheet.cell(2, OCR_COLUMNS.index("дз_пени") + 1).value is None
    assert sheet.cell(2, OCR_COLUMNS.index("фио") + 1).data_type != "f"
    with ZipFile(io.BytesIO(export_csv_zip(docs))) as archive:
        assert archive.read("ocr.csv").startswith(b"\xef\xbb\xbf")
        assert b"'=" in archive.read("ocr.csv")
        assert "quality.csv" in archive.namelist()


def test_real_local_smtp_attachment_and_idempotency(tmp_path):
    cfg = config(tmp_path)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        cfg.smtp_port = sock.getsockname()[1]
    store = Store(cfg.runtime_dir)
    source = tmp_path / "court.pdf"
    source.write_bytes(b"%PDF-demo-attachment")
    doc_id, _ = store.add_document(
        "court.pdf", source, hashlib.sha256(source.read_bytes()).hexdigest(), store.create_batch()
    )
    result = ExtractionResult(
        document_type="legal_act",
        table="legal",
        needs_lawyer=True,
        markers=[MarkerMatch(marker_id=6, phrase="в иске отказать", quote="в иске отказать", page=1)],
    )
    store.finish(doc_id, result)
    mail = MailService(store, cfg)
    mail.start()
    try:
        assert mail.send()["sent"] == 1
        assert mail.send()["skipped"] == 1
        received = list((cfg.runtime_dir / "mailbox").glob("*.eml"))
        assert len(received) == 1
        message = BytesParser(policy=policy.default).parsebytes(received[0].read_bytes())
        assert message["To"] == "lawyer@demo.local"
        assert list(message.iter_attachments())[0].get_payload(decode=True) == source.read_bytes()
        assert store.list_outbox()[0]["status"] == "local"
    finally:
        mail.stop()


def test_model_rejects_hallucinations_and_preserves_local_values(tmp_path, monkeypatch):
    cfg = config(tmp_path)
    cfg.model_provider = "openai-compatible"
    result = ExtractionResult(
        document_type="court_order",
        table="ocr",
        fields={
            "инн": ExtractedField(),
            "дело_номер": ExtractedField(value="2-1/2025", status="extracted", confidence=1),
        },
        pages=[PageText(number=1, text="ИНН 000123456789. Дело 2-1/2025.")],
    )
    content = {
        "fields": {
            "инн": {"value": "999999999999", "quote": "ИНН 000123456789", "page": 1},
            "дело_номер": {"value": "fake", "quote": "fake", "page": 1},
        }
    }

    def post(*args, **kwargs):
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(content)}}]},
            request=httpx.Request("POST", "https://example.test"),
        )

    monkeypatch.setattr(httpx.Client, "post", post)
    output = ModelAdapter(cfg).enrich(result)
    assert output.fields["инн"].value is None
    assert output.fields["дело_номер"].value == "2-1/2025"
    assert any(i.code == "model_ungrounded" for i in output.issues)

    def unavailable(*args, **kwargs):
        raise httpx.ConnectError("no connection")

    monkeypatch.setattr(httpx.Client, "post", unavailable)
    assert ModelAdapter(cfg).enrich(result).issues[-1].code == "model_unavailable"


def test_queue_recovery_keeps_completed_and_flags_ambiguous_mail(tmp_path):
    store = Store(tmp_path)
    doc_id, _ = store.add_document("x.pdf", tmp_path / "x.pdf", "digest", store.create_batch())
    assert store.claim()["id"] == doc_id
    store.recover()
    assert store.claim()["id"] == doc_id
    store.finish(doc_id, ExtractionResult())
    store.recover()
    assert store.claim() is None


def test_corrupt_and_encrypted_pdf(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a PDF")
    with pytest.raises(Exception):
        read_pdf(bad)
    encrypted = tmp_path / "encrypted.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page()
        pdf.save(encrypted, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="secret")
    with pytest.raises(ValueError, match="паролем"):
        read_pdf(encrypted)


def test_mixed_pdf_routes_pages_independently(tmp_path):
    # Real Tesseract route on an image-only page, including its content-hash cache.
    if not __import__("shutil").which("tesseract"):
        pytest.skip("Tesseract is not installed")
    path = tmp_path / "mixed.pdf"
    with pymupdf.open() as source:
        page = source.new_page()
        page.insert_text((40, 80), "Court document reference ABC123 and debt amount 1245 rubles", fontsize=16)
        png = page.get_pixmap(dpi=180).tobytes("png")
        source.new_page().insert_image(pymupdf.Rect(0, 0, 595, 842), stream=png)
        source.save(path)
    pages = read_pdf(path, tmp_path / "cache")
    assert [p.method for p in pages] == ["text", "ocr"]
    assert "ABC123" in pages[1].text
    assert read_pdf(path, tmp_path / "cache") == pages


def test_fssp_and_legal_cases_do_not_depend_on_file_names(tmp_path):
    pdf = ROOT / "data/legal_acts/Акт_02.pdf"
    result = process_file(pdf, "unrelated.pdf", Settings(cache_dir=ROOT / "data/cache"))
    assert result.document_type == "legal_act" and result.needs_lawyer
    assert any(m.marker_id == 2 for m in result.markers)
