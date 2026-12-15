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


class RevisionConflict(Exception):
    pass


def summary(result: dict | None) -> dict:
    extracted = result or {}
    fields = extracted.get("fields", {})
    return {
        "document_type": extracted.get("document_type", "unknown"),
        "needs_lawyer": extracted.get("needs_lawyer", False),
        "pages_count": len(extracted.get("pages", [])),
        "ocr_pages": sum(p["method"] == "ocr" for p in extracted.get("pages", [])),
        "field_count": sum(f["value"] is not None for f in fields.values()),
        "missing_count": sum(f["value"] is None for f in fields.values()),
        "issue_count": len(extracted.get("issues", [])),
    }


def requires_review(result: ExtractionResult) -> bool:
    required = (
        ("фио", "дело_номер", "дз_осн")
        if result.table == "ocr"
        else (("DbtrName", "IpNo", "DocType") if result.table == "xml" else ())
    )
    return (
        any(not result.fields.get(k) or result.fields[k].value is None for k in required)
        or any(i.severity != "info" for i in result.issues)
        or result.document_type == "unknown"
    )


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
            columns = {row[1] for row in db.execute("PRAGMA table_info(documents)")}
            if "revision" not in columns:
                db.execute("ALTER TABLE documents ADD COLUMN revision INTEGER NOT NULL DEFAULT 0")
            if "summary_json" not in columns:
                db.execute("ALTER TABLE documents ADD COLUMN summary_json TEXT")
                for row in db.execute("SELECT id,result FROM documents").fetchall():
                    db.execute(
                        "UPDATE documents SET summary_json=? WHERE id=?",
                        (
                            json.dumps(summary(json.loads(row["result"]) if row["result"] else None)),
                            row["id"],
                        ),
                    )
            db.execute("CREATE INDEX IF NOT EXISTS documents_status_created ON documents(status,created_at)")
            db.execute("CREATE INDEX IF NOT EXISTS documents_created ON documents(created_at)")
            # Legal routing is a separate queue, not a demand to check debt fields.
            rows = db.execute(
                "SELECT id FROM documents WHERE status='review' AND reviewed=0 "
                "AND json_extract(result,'$.table')='legal' "
                "AND json_extract(summary_json,'$.issue_count')=0"
            ).fetchall()
            for row in rows:
                db.execute("UPDATE documents SET status='ready' WHERE id=?", (row["id"],))
                db.execute(
                    "INSERT INTO audit(document_id,created_at,action,payload) VALUES(?,?,?,?)",
                    (
                        row["id"],
                        now(),
                        "review_policy",
                        json.dumps(
                            {
                                "before": "review",
                                "after": "ready",
                                "reason": "legal_route_separate",
                            }
                        ),
                    ),
                )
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
        db = sqlite3.connect(self.database, timeout=30)
        try:
            db.row_factory = sqlite3.Row
            with db:
                yield db
        finally:
            db.close()

    def create_batch(self) -> str:
        batch_id = uuid.uuid4().hex
        with self.connect() as db:
            db.execute("INSERT INTO batches VALUES (?, ?)", (batch_id, now()))
        return batch_id

    def add_document(self, filename: str, path: Path, digest: str, batch_id: str) -> tuple[str, bool]:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            return self._add_document(db, filename, path, digest, batch_id)

    def _add_document(self, db, filename: str, path: Path, digest: str, batch_id: str) -> tuple[str, bool]:
        existing = db.execute("SELECT id FROM documents WHERE sha256=?", (digest,)).fetchone()
        doc_id = existing["id"] if existing else uuid.uuid4().hex
        if not existing:
            db.execute(
                "INSERT INTO documents(id,filename,path,sha256,batch_id,created_at) VALUES(?,?,?,?,?,?)",
                (doc_id, filename, self.encode_path(path), digest, batch_id, now()),
            )
        db.execute("INSERT OR IGNORE INTO batch_documents VALUES(?,?)", (batch_id, doc_id))
        return doc_id, existing is None

    def add_batch(self, documents: list[tuple[str, Path, str]]) -> tuple[str, list[Path]]:
        """Register a whole batch atomically; return paths the caller can discard as duplicates."""
        batch_id = uuid.uuid4().hex
        duplicates = []
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO batches VALUES (?, ?)", (batch_id, now()))
            for filename, path, digest in documents:
                _, added = self._add_document(db, filename, path, digest, batch_id)
                if not added:
                    duplicates.append(path)
        return batch_id, duplicates

    def retry_failed(self, doc_id: str) -> bool:
        with self.connect() as db:
            saved = db.execute(
                "UPDATE documents SET status='queued',error=NULL "
                "WHERE id=? AND status='error' AND result IS NULL AND revision=0",
                (doc_id,),
            )
            if saved.rowcount != 1:
                return False
            db.execute(
                "INSERT INTO audit(document_id,created_at,action,payload) VALUES(?,?,?,?)",
                (doc_id, now(), "retry", json.dumps({"before": "error", "after": "queued"})),
            )
        return True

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
        review = requires_review(result)
        with self.connect() as db:
            db.execute(
                "UPDATE documents SET status=?, result=?, original_result=?,summary_json=?,error=NULL WHERE id=?",
                (
                    "review" if review else "ready",
                    payload,
                    payload,
                    json.dumps(summary(result.model_dump())),
                    doc_id,
                ),
            )

    def refresh_unreviewed(self, doc_id: str, result: ExtractionResult, revision: int, digest: str):
        """Explicit local maintenance; never overwrite any human correction/review.

        Keep the first machine result, original file, assignments, links and mail.
        Revision also invalidates existing source anchors and recovery confirmations.
        """
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
            if not row or row["revision"] != revision or row["sha256"] != digest:
                raise RevisionConflict
            previous = json.loads(row["result"] or "null")
            if (
                not previous
                or row["reviewed"]
                or row["status"] not in {"ready", "review"}
                or any(
                    f.get("status") == "corrected" or f.get("evidence", {}).get("method") == "human"
                    for f in previous.get("fields", {}).values()
                )
                or db.execute(
                    "SELECT 1 FROM audit WHERE document_id=? AND action IN ('edit','review')", (doc_id,)
                ).fetchone()
            ):
                raise ValueError("Документ уже редактировался или подтверждён сотрудником")
            if any(previous.get(k) != getattr(result, k) for k in ("document_type", "table", "needs_lawyer")):
                raise ValueError("Изменился тип документа или маршрут; нужна отдельная проверка")
            changes = {
                key: {"before": previous.get("fields", {}).get(key), "after": field.value}
                for key, field in result.fields.items()
                if field.model_dump() != previous.get("fields", {}).get(key)
            }
            db.execute(
                "UPDATE documents SET result=?,summary_json=?,status=?,revision=revision+1 WHERE id=?",
                (
                    result.model_dump_json(),
                    json.dumps(summary(result.model_dump())),
                    "review" if requires_review(result) else "ready",
                    doc_id,
                ),
            )
            changes["_processing"] = {
                "reason": "local_ocr_refinement",
                "engine": result.engine,
                "issues_before": previous.get("issues", []),
                "issues_after": [i.model_dump() for i in result.issues],
            }
            db.execute(
                "INSERT INTO audit(document_id,created_at,action,payload) VALUES(?,?,?,?)",
                (doc_id, now(), "processed", json.dumps(changes, ensure_ascii=False)),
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

    def list_documents(
        self, page: int | None = None, page_size=20, query="", status="all", document_type="all"
    ):
        clauses, params = [], []
        if query:
            expressions = ["d.filename"] + [
                f"json_extract(d.result,'$.fields.\"{key}\".value')"
                for key in ("дело_номер", "IdDeloNo", "IdDocNo", "IpNo", "фио", "DbtrName", "инн", "снилс")
            ]
            clauses.append(
                "("
                + " OR ".join(
                    f"instr(CASEFOLD(COALESCE(CAST({value} AS TEXT),'')),?)>0" for value in expressions
                )
                + ")"
            )
            params.extend([query.casefold()] * len(expressions))
        if status == "lawyer":
            clauses.append("json_extract(d.summary_json,'$.needs_lawyer')=1")
        elif status != "all":
            clauses.append("d.status=?")
            params.append(status)
        if document_type != "all":
            clauses.append("COALESCE(json_extract(d.summary_json,'$.document_type'),'unknown')=?")
            params.append(document_type)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.connect() as db:
            db.create_function("CASEFOLD", 1, str.casefold, deterministic=True)
            total = db.execute("SELECT COUNT(*) FROM documents d" + where, params).fetchone()[0]
            if page is not None:
                page = min(page, max(1, (total + page_size - 1) // page_size))
            sql = (
                "SELECT d.id,d.filename,d.sha256,d.batch_id,d.status,d.created_at,d.error,d.reviewed,"
                "d.revision,d.summary_json,o.status AS recipient_status FROM documents d "
                "LEFT JOIN outbox o ON d.id=o.document_id" + where + " ORDER BY d.created_at DESC,d.id"
            )
            if page is not None:
                sql += " LIMIT ? OFFSET ?"
                params += [page_size, (page - 1) * page_size]
            rows = db.execute(
                sql,
                params,
            ).fetchall()
        result = []
        for row in rows:
            doc = dict(row)
            encoded = doc.pop("summary_json")
            doc.update(json.loads(encoded) if encoded else summary(None))
            result.append(doc)
        return {"items": result, "total": total, "page": page, "page_size": page_size} if page else result

    def document_summary(self, doc_id: str):
        with self.connect() as db:
            row = db.execute(
                "SELECT d.id,d.filename,d.sha256,d.batch_id,d.status,d.created_at,d.error,d.reviewed,"
                "d.revision,d.summary_json,o.status AS recipient_status FROM documents d "
                "LEFT JOIN outbox o ON d.id=o.document_id WHERE d.id=?",
                (doc_id,),
            ).fetchone()
        if row is None:
            return None
        value = dict(row)
        encoded = value.pop("summary_json")
        return value | (json.loads(encoded) if encoded else summary(None))

    def overview_counts(self):
        # Aggregate compact metadata in SQLite; never load OCR texts for dashboard counts.
        with self.connect() as db:
            row = db.execute("""
                SELECT COUNT(*) AS total,
                    SUM(d.status IN ('ready','review')) AS processed,
                    SUM(d.status='review') AS review,
                    SUM(COALESCE(json_extract(d.summary_json,'$.needs_lawyer'),0)) AS lawyer,
                    SUM(COALESCE(json_extract(d.summary_json,'$.needs_lawyer'),0)=1 AND
                        COALESCE(o.status,'') NOT IN ('local','sent','sending','uncertain')) AS pending_lawyer,
                    SUM(d.status='error') AS errors,
                    SUM(CASE WHEN lower(d.filename) LIKE '%.pdf' THEN
                        COALESCE(json_extract(d.summary_json,'$.pages_count'),0) ELSE 0 END) AS pages,
                    SUM(COALESCE(json_extract(d.summary_json,'$.ocr_pages'),0)) AS ocr_pages,
                    MAX(d.status IN ('queued','processing')) AS processing
                FROM documents d LEFT JOIN outbox o ON d.id=o.document_id
            """).fetchone()
            by_type = {
                item["kind"]: item["amount"]
                for item in db.execute("""
                    SELECT COALESCE(json_extract(summary_json,'$.document_type'),'unknown') AS kind,
                        COUNT(*) AS amount FROM documents GROUP BY kind
                """)
            }
        counts = {key: value or 0 for key, value in dict(row).items()}
        counts["processing"] = bool(counts["processing"])
        return counts | {"by_type": by_type}

    def batches(self):
        with self.connect() as db:
            rows = db.execute("""SELECT b.id,b.created_at, COUNT(d.id) AS total,
                SUM(CASE WHEN d.status NOT IN ('queued','processing') THEN 1 ELSE 0 END) AS done,
                SUM(CASE WHEN d.status='error' THEN 1 ELSE 0 END) AS errors
                FROM batches b LEFT JOIN batch_documents bd ON b.id=bd.batch_id
                LEFT JOIN documents d ON bd.document_id=d.id GROUP BY b.id ORDER BY b.created_at DESC""").fetchall()
        return [dict(r) | {"status": "complete" if r["total"] == r["done"] else "processing"} for r in rows]

    def update(self, doc_id: str, result: ExtractionResult, changes: dict, reviewed: bool, revision: int):
        with self.connect() as db:
            saved = db.execute(
                "UPDATE documents SET result=?,reviewed=?,status=?,summary_json=?,revision=revision+1 WHERE id=? AND revision=?",
                (
                    result.model_dump_json(),
                    int(reviewed),
                    "ready" if reviewed else "review",
                    json.dumps(summary(result.model_dump())),
                    doc_id,
                    revision,
                ),
            )
            if saved.rowcount != 1:
                raise RevisionConflict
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
