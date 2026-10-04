"""Isolated end-to-end review of the current API, workers, export and local SMTP.

Default profile is offline. An explicit proxy profile makes paid model requests.
The working registry and mailbox are never used.
"""

import argparse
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
from app.main import create_app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

CASES = (
    "data/raw/courts_anonymized/ocr/orders_electronic/ocr_006.pdf",
    "data/raw/courts_anonymized/ocr/writs_scan/ocr_015.pdf",
    "data/raw/courts_anonymized/ocr/writs_electronic/ocr_017.pdf",
    "data/raw/courts_anonymized/fssp/O_IP_ACT_END_END/fssp_001.xml",
    "data/raw/courts_anonymized/fssp/O_IP_ACT_RETURN/fssp_018.pdf",
    "data/legal_acts/Акт_11.pdf",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default="local")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        smtp_port = sock.getsockname()[1]
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="energo-pipeline-review-") as runtime:
        cfg = Settings.from_model_config(
            profile=args.profile,
            runtime_dir=Path(runtime),
            cache_dir=ROOT / "data/cache",
            mail_mode="local",
            smtp_port=smtp_port,
            auto_mail=True,
            worker_processes=2,
        )
        app = create_app(cfg)
        with TestClient(app, base_url="http://127.0.0.1") as client:
            inputs = [("files", (Path(name).name, (ROOT / name).read_bytes())) for name in CASES]
            inputs += [("files", ("broken.xml", b"not xml"))]
            response = client.post("/api/batches", files=inputs)
            response.raise_for_status()
            assert response.json()["total"] == 7
            started = time.monotonic()
            while time.monotonic() - started < 420:
                overview = client.get("/api/overview").json()
                if not overview["processing"] and len(client.get("/api/outbox").json()) == 1:
                    break
                time.sleep(0.2)
            else:
                raise AssertionError("Pipeline did not finish within the declared test deadline")
            documents = client.get("/api/documents").json()
            assert len(documents) == 7
            assert overview["processed"] == 6 and overview["errors"] == 1
            assert overview["by_type"] == {
                "court_order": 1,
                "execution_writ": 2,
                "fssp": 2,
                "legal_act": 1,
                "unknown": 1,
            }
            result_entries = [client.get(f"/api/documents/{d['id']}").json() for d in documents]
            runs = [
                d["result"]["model_run"] for d in result_entries if (d.get("result") or {}).get("model_run")
            ]
            model_failures = [r for r in runs if r["status"] != "completed"]
            # Keep provider failures visible without skipping export/mail fallback checks.
            (args.output / "model-runs.json").write_text(
                json.dumps(runs, ensure_ascii=False, indent=2)
            )
            if cfg.model_provider != "local":
                assert runs and all(r["schema_version"] == "1.2" for r in runs)
                for doc in result_entries:
                    if not doc.get("result"):
                        continue
                    for field in doc["result"]["fields"].values():
                        if "llm" in field["evidence"]["method"] and field["value"] is not None:
                            if "verified_rule" in field["evidence"]["method"]:
                                assert field["status"] in {"extracted", "uncertain"}
                            else:
                                assert field["status"] == "uncertain" and doc["status"] == "review"
            duplicate = client.post("/api/batches", files=[inputs[0]])
            duplicate.raise_for_status()
            assert client.get("/api/overview").json()["total"] == 7
            editable = next(d for d in result_entries if d["filename"] == "ocr_017.pdf")
            value = editable["result"]["fields"]["дело_дата"]["value"]
            payload = {"revision": editable["revision"], "updates": {"дело_дата": value}, "reviewed": False}
            assert client.patch(f"/api/documents/{editable['id']}", json=payload).status_code == 200
            assert client.patch(f"/api/documents/{editable['id']}", json=payload).status_code == 409
            updated = client.get(f"/api/documents/{editable['id']}").json()
            assert len(updated["audit"]) == 1 and updated["revision"] == editable["revision"] + 1
            checked = client.patch(
                f"/api/documents/{editable['id']}",
                json={
                    "revision": updated["revision"],
                    "reviewed": True,
                },
            )
            checked.raise_for_status()
            assert client.get(f"/api/documents/{editable['id']}").json()["reviewed"] is True
            xlsx = client.get("/api/export?format=xlsx")
            xlsx.raise_for_status()
            (args.output / "result.xlsx").write_bytes(xlsx.content)
            workbook = load_workbook(io.BytesIO(xlsx.content))
            assert [c.value for c in workbook["Судебные документы"][1]] == OCR_COLUMNS
            assert [c.value for c in workbook["ФССП"][1]] == XML_COLUMNS
            assert "broken.xml" in str(list(workbook["Контроль качества"].values))
            csv = client.get("/api/export?format=csv")
            csv.raise_for_status()
            (args.output / "result-csv.zip").write_bytes(csv.content)
            assert len(zipfile.ZipFile(io.BytesIO(csv.content)).namelist()) == 5
            repeat = client.post("/api/outbox/send", json={}).json()
            assert repeat == {"sent": 0, "skipped": 1, "errors": []}
            mails = list(Path(runtime, "mailbox").glob("*.eml"))
            assert len(mails) == 1
            received = mails[0].read_bytes()
            attachment = next(BytesParser(policy=policy.default).parsebytes(received).iter_attachments())
            expected = (ROOT / CASES[-1]).read_bytes()
            assert attachment.get_payload(decode=True) == expected
            (args.output / "mail.eml").write_bytes(received)
            page_doc = next(d for d in documents if d["filename"] == "ocr_017.pdf")
            preview = client.get(f"/api/documents/{page_doc['id']}/pages/1")
            assert preview.status_code == 200 and preview.headers["content-type"] == "image/png"
            report = {
                "profile": args.profile,
                "worker_processes": cfg.worker_processes,
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "scope": "fresh isolated registry; warm OCR cache; real local SMTP; optional paid API",
                "overview": overview,
                "model_runs": runs,
                "model_failures": len(model_failures),
                "duplicate_preserves_count": True,
                "revision_conflict": 409,
                "human_review": True,
                "xlsx_exact_columns": True,
                "csv_members": 5,
                "failed_document_present_in_export": True,
                "mail_count": 1,
                "attachment_sha256": hashlib.sha256(expected).hexdigest(),
                "repeat_delivery": repeat,
                "pdf_preview": 200,
            }
            (args.output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
            print(
                json.dumps(
                    {
                        "profile": args.profile,
                        "documents": 7,
                        "model_runs": len(runs),
                        "model_failures": len(model_failures),
                        "mail_count": 1,
                        "all_assertions": "passed",
                    },
                    ensure_ascii=False,
                )
            )
            if model_failures:
                raise SystemExit(1)


if __name__ == "__main__":
    main()
