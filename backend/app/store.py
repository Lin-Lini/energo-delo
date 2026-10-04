"""SQLite stores durable jobs, immutable originals, corrections and outbox state."""

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app.config import ROOT
from app.domain import ExtractionResult


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, directory: Path):
        self.directory = directory.resolve()
        directory.mkdir(parents=True, exist_ok=True)
        self.database = directory / "energo.sqlite3"
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS batches (
                    id TEXT PRIMARY KEY, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY, filename TEXT NOT NULL, path TEXT NOT NULL,
                    sha256 TEXT NOT NULL UNIQUE, batch_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued', created_at TEXT NOT NULL,
                    result TEXT, original_result TEXT, error TEXT, reviewed INTEGER DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS batch_documents (
                    batch_id TEXT NOT NULL, document_id TEXT NOT NULL,
                    PRIMARY KEY(batch_id, document_id)
                );
                CREATE TABLE IF NOT EXISTS audit (
                    id INTEGER PRIMARY KEY, document_id TEXT NOT NULL, created_at TEXT NOT NULL,
                    action TEXT NOT NULL, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS outbox (
                    id TEXT PRIMARY KEY, document_id TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL, status TEXT NOT NULL,
                    recipient TEXT NOT NULL, subject TEXT NOT NULL,
                    path TEXT NOT NULL, error TEXT
                );
            """)
            # Paths in a shared runtime must work both on the host and in Docker.
            for table in ("documents", "outbox"):
                for row in db.execute(f"SELECT id,path FROM {table}").fetchall():
                    path = row["path"]
                    if Path(path).is_absolute():
                        db.execute(
                            f"UPDATE {table} SET path=? WHERE id=?", (self.encode_path(Path(path)), row["id"])
                        )

    def encode_path(self, path: Path) -> str:
        path = path.resolve()
        if path.is_relative_to(self.directory):
            return "runtime:" + path.relative_to(self.directory).as_posix()
        if path.is_relative_to(ROOT):
            return "repo:" + path.relative_to(ROOT).as_posix()
        return str(path)

    def decode_path(self, path: str) -> str:
        if path.startswith("runtime:"):
            return str(self.directory / path.removeprefix("runtime:"))
        if path.startswith("repo:"):
            return str(ROOT / path.removeprefix("repo:"))
        return path

    def resolved(self, row) -> dict:
        value = dict(row)
        value["path"] = self.decode_path(value["path"])
        return value

    @contextmanager
    def connect(self):
        with sqlite3.connect(self.database, timeout=30) as db:
            db.row_factory = sqlite3.Row
            yield db

    def create_batch(self) -> str:
        batch_id = uuid.uuid4().hex
        with self.connect() as db:
            db.execute("INSERT INTO batches VALUES (?, ?)", (batch_id, now()))
        return batch_id

    def add_document(self, filename: str, path: Path, digest: str, batch_id: str) -> tuple[str, bool]:
        with self.connect() as db:
            existing = db.execute("SELECT id FROM documents WHERE sha256=?", (digest,)).fetchone()
            doc_id = existing["id"] if existing else uuid.uuid4().hex
            if not existing:
                db.execute(
                    "INSERT INTO documents(id,filename,path,sha256,batch_id,created_at) VALUES(?,?,?,?,?,?)",
                    (doc_id, filename, self.encode_path(path), digest, batch_id, now()),
                )
            db.execute("INSERT OR IGNORE INTO batch_documents VALUES(?,?)", (batch_id, doc_id))
        return doc_id, existing is None

    def recover(self):
        with self.connect() as db:
            db.execute("UPDATE documents SET status='queued' WHERE status='processing'")
            db.execute(
                "UPDATE outbox SET status='uncertain', error='Процесс прерван во время доставки; проверьте ящик перед повтором.' WHERE status='sending'"
            )

    def claim(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM documents WHERE status='queued' ORDER BY created_at LIMIT 1"
            ).fetchone()
            if row:
                db.execute("UPDATE documents SET status='processing' WHERE id=?", (row["id"],))
            return self.resolved(row) if row else None

    def finish(self, doc_id: str, result: ExtractionResult):
        payload = result.model_dump_json()
        required = (
            ("фио", "дело_номер", "дз_осн")
            if result.table == "ocr"
            else (("DbtrName", "IpNo", "DocType") if result.table == "xml" else ())
        )
        missing_required = any(not result.fields.get(k) or result.fields[k].value is None for k in required)
        review = (
            missing_required
            or any(i.severity != "info" for i in result.issues)
            or result.document_type == "unknown"
            or result.needs_lawyer
        )
        with self.connect() as db:
            db.execute(
                "UPDATE documents SET status=?, result=?, original_result=?,error=NULL WHERE id=?",
                ("review" if review else "ready", payload, payload, doc_id),
            )

    def fail(self, doc_id: str, error: str):
        with self.connect() as db:
            db.execute("UPDATE documents SET status='error',error=? WHERE id=?", (error[:1000], doc_id))

    def get(self, doc_id: str):
        with self.connect() as db:
            row = db.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
            if not row:
                return None
            doc = self.resolved(row)
            doc["result"] = json.loads(doc["result"]) if doc["result"] else None
            doc["audit"] = [
                dict(x) | {"payload": json.loads(x["payload"])}
                for x in db.execute("SELECT * FROM audit WHERE document_id=? ORDER BY id", (doc_id,))
            ]
            doc.pop("original_result", None)
            return doc

    def list_documents(self):
        with self.connect() as db:
            rows = db.execute(
                "SELECT d.*, o.status AS recipient_status FROM documents d LEFT JOIN outbox o ON d.id=o.document_id ORDER BY d.created_at DESC"
            ).fetchall()
        result = []
        for row in rows:
            doc = dict(row)
            extracted = json.loads(doc.pop("result")) if row["result"] else {}
            doc.pop("original_result", None)
            doc.pop("path", None)
            fields = extracted.get("fields", {})
            doc.update(
                document_type=extracted.get("document_type", "unknown"),
                needs_lawyer=extracted.get("needs_lawyer", False),
                pages_count=len(extracted.get("pages", [])),
                field_count=sum(f["value"] is not None for f in fields.values()),
                missing_count=sum(f["value"] is None for f in fields.values()),
                issue_count=len(extracted.get("issues", [])),
            )
            result.append(doc)
        return result

    def batches(self):
        with self.connect() as db:
            rows = db.execute("""SELECT b.id,b.created_at, COUNT(d.id) AS total,
                SUM(CASE WHEN d.status NOT IN ('queued','processing') THEN 1 ELSE 0 END) AS done,
                SUM(CASE WHEN d.status='error' THEN 1 ELSE 0 END) AS errors
                FROM batches b LEFT JOIN batch_documents bd ON b.id=bd.batch_id
                LEFT JOIN documents d ON bd.document_id=d.id GROUP BY b.id ORDER BY b.created_at DESC""").fetchall()
        return [dict(r) | {"status": "complete" if r["total"] == r["done"] else "processing"} for r in rows]

    def update(self, doc_id: str, result: ExtractionResult, changes: dict, reviewed: bool):
        with self.connect() as db:
            db.execute(
                "UPDATE documents SET result=?,reviewed=?,status=? WHERE id=?",
                (result.model_dump_json(), int(reviewed), "ready" if reviewed else "review", doc_id),
            )
            db.execute(
                "INSERT INTO audit(document_id,created_at,action,payload) VALUES(?,?,?,?)",
                (doc_id, now(), "review" if reviewed else "edit", json.dumps(changes, ensure_ascii=False)),
            )

    def completed(self):
        with self.connect() as db:
            return [
                self.resolved(r)
                for r in db.execute("SELECT * FROM documents WHERE result IS NOT NULL ORDER BY filename")
            ]

    def export_rows(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM documents ORDER BY filename")]

    def list_outbox(self):
        with self.connect() as db:
            rows = db.execute(
                "SELECT o.*, d.filename FROM outbox o JOIN documents d ON d.id=o.document_id ORDER BY o.created_at DESC"
            ).fetchall()
        return [
            self.resolved(r) | {"to": r["recipient"], "attachments": [Path(r["filename"]).name]} for r in rows
        ]
