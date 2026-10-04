from pathlib import Path

from app.config import ROOT, Settings
from app.main import create_app
from app.store import Store
from fastapi.testclient import TestClient


def test_runtime_paths_survive_directory_move(tmp_path):
    original = tmp_path / "original"
    store = Store(original)
    source = original / "uploads/document.xml"
    source.parent.mkdir()
    source.write_bytes(b"<OIp />")
    doc_id, _ = store.add_document("document.xml", source, "unique", store.create_batch())
    with store.connect() as db:
        assert db.execute("SELECT path FROM documents").fetchone()[0] == "runtime:uploads/document.xml"
    moved = tmp_path / "moved"
    original.rename(moved)
    reopened = Store(moved)
    assert Path(reopened.get(doc_id)["path"]).read_bytes() == b"<OIp />"
    assert reopened.claim()["path"] == str(moved / "uploads/document.xml")


def test_repo_paths_are_portable(tmp_path):
    store = Store(tmp_path)
    assert store.encode_path(ROOT / "data/legal_acts/Акт_02.pdf") == "repo:data/legal_acts/Акт_02.pdf"
    assert store.decode_path("repo:data/legal_acts/Акт_02.pdf") == str(ROOT / "data/legal_acts/Акт_02.pdf")


def test_retry_only_failed_documents(tmp_path):
    app = create_app(Settings(runtime_dir=tmp_path), run_worker=False)
    store = app.state.store
    doc_id, _ = store.add_document("test.pdf", tmp_path / "test.pdf", "hash", store.create_batch())
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.post(f"/api/documents/{doc_id}/retry").status_code == 409
        store.fail(doc_id, "Temporary OCR failure")
        assert client.post(f"/api/documents/{doc_id}/retry").status_code == 202
        assert store.get(doc_id)["status"] == "queued"
        assert store.get(doc_id)["error"] is None
