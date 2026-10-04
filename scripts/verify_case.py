"""Verify all supplied files, exact templates, exports and legal mail in an isolated registry.

Uses the local profile. Model quality is measured separately by evaluate.py.
"""

import argparse
import csv
import hashlib
import io
import json
import socket
import sys
import tempfile
import time
import zipfile
from email import policy
from email.parser import BytesParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import Settings  # noqa: E402
from app.domain import OCR_COLUMNS, XML_COLUMNS  # noqa: E402
from app.extraction.triage import MARKER_PHRASES  # noqa: E402
from app.main import create_app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402


def check_materials():
    files = 0
    for folder, key in [(ROOT / "data/raw/courts_anonymized", "path"), (ROOT / "data/legal_acts", "file")]:
        manifest = json.loads((folder / "manifest.json").read_text())
        for entry in manifest["files"]:
            path = folder / entry[key]
            assert path.stat().st_size == entry["bytes"], f"Material size differs: {entry[key]}"
            assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"], (
                f"Material checksum differs: {entry[key]}"
            )
            files += 1
    for filename, columns in [("ocr_template.csv", OCR_COLUMNS), ("xml_template.csv", XML_COLUMNS)]:
        with (ROOT / "data/raw/courts_anonymized/templates" / filename).open(
            encoding="utf-8-sig", newline=""
        ) as stream:
            assert next(csv.reader(stream)) == columns
    phrases = [
        line.strip() for line in (ROOT / "data/legal_markers.txt").read_text().splitlines() if line.strip()
    ]
    assert phrases[1:] == list(MARKER_PHRASES.values())
    return {
        "files": files,
        "sha256": "all_match",
        "templates": "exact_columns",
        "marker_phrases": len(MARKER_PHRASES),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/tmp/case-verification")
    args = parser.parse_args()
    materials = check_materials()
    args.output.mkdir(parents=True, exist_ok=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="energo-case-review-") as runtime:
        cfg = Settings.from_model_config(
            profile="local",
            runtime_dir=Path(runtime),
            mail_mode="local",
            smtp_port=port,
            auto_mail=True,
            worker_processes=2,
        )
        with TestClient(create_app(cfg), base_url="http://127.0.0.1") as client:
            imported = client.post("/api/batches/demo")
            imported.raise_for_status()
            assert imported.json()["total"] == imported.json()["added"] == 76
            start = time.monotonic()
            while time.monotonic() - start < 240:
                overview = client.get("/api/overview").json()
                if not overview["processing"] and len(client.get("/api/outbox").json()) == 11:
                    break
                time.sleep(0.2)
            else:
                raise AssertionError("Full case pipeline did not finish within 240 seconds")
            assert overview["processed"] == overview["total"] == 76 and overview["errors"] == 0
            assert overview["by_type"] == {
                "court_order": 11,
                "execution_writ": 12,
                "fssp": 42,
                "legal_act": 11,
            }
            assert overview["lawyer"] == 11 and overview["pending_lawyer"] == 0
            documents = client.get("/api/documents").json()
            by_id = {d["id"]: d for d in documents}
            xlsx = client.get("/api/export?format=xlsx")
            xlsx.raise_for_status()
            (args.output / "result.xlsx").write_bytes(xlsx.content)
            workbook = load_workbook(io.BytesIO(xlsx.content))
            for title, columns, rows in [
                ("Судебные документы", OCR_COLUMNS, 23),
                ("ФССП", XML_COLUMNS, 42),
            ]:
                sheet = workbook[title]
                assert [c.value for c in sheet[1]] == columns
                assert sheet.max_row == rows + 1
            exported_csv = client.get("/api/export?format=csv")
            exported_csv.raise_for_status()
            (args.output / "result-csv.zip").write_bytes(exported_csv.content)
            with zipfile.ZipFile(io.BytesIO(exported_csv.content)) as archive:
                assert len(archive.namelist()) == 5
                assert all(archive.read(name).startswith(b"\xef\xbb\xbf") for name in archive.namelist())
            outbox = client.get("/api/outbox").json()
            assert all(mail["status"] == "local" for mail in outbox)
            for mail in outbox:
                eml = client.get(f"/api/outbox/{mail['id']}/file")
                eml.raise_for_status()
                message = BytesParser(policy=policy.default).parsebytes(eml.content)
                attachments = list(message.iter_attachments())
                assert len(attachments) == 1
                source = client.get(f"/api/documents/{mail['document_id']}/file")
                source.raise_for_status()
                assert attachments[0].get_payload(decode=True) == source.content
                assert by_id[mail["document_id"]]["document_type"] == "legal_act"
            received = list((Path(runtime) / "mailbox").glob("*.eml"))
            assert len(received) == 11
            assert client.post("/api/outbox/send", json={}).json() == {"sent": 0, "skipped": 11, "errors": []}
            duplicate = client.post("/api/batches/demo").json()
            assert duplicate["added"] == 0 and duplicate["duplicates"] == 76
            report = {
                "materials": materials,
                "profile": "local",
                "documents": 76,
                "pdf_pages": overview["pages"],
                "types": overview["by_type"],
                "processing_errors": 0,
                "xlsx_exact_columns": True,
                "csv_bom": True,
                "received_local_smtp": 11,
                "attachments_equal_originals": 11,
                "duplicate_import_added": 0,
                "duplicate_delivery_sent": 0,
                "scope": "full supplied corpus; isolated registry; real local SMTP; no external email or model calls; field correctness measured separately",
            }
            (args.output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
