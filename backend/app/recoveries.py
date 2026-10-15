"""Explicit recovery matters aggregate proceedings, documents and existing legal tasks."""

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.store import now

EntityId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class MatterFields(Input):
    title: str = Field(min_length=3, max_length=200)
    company: str = Field(min_length=2, max_length=200)
    company_role: Literal["creditor", "debtor", "other"]
    counterparty: str = Field(default="", max_length=200)
    account: str = Field(default="", max_length=100)
    contract: str = Field(default="", max_length=200)
    owner: str = Field(default="", max_length=120)
    status: Literal["active", "on_hold", "closed"] = "active"
    notes: str = Field(default="", max_length=3000)


class MatterCreate(MatterFields):
    request_id: EntityId
    document_id: EntityId | None = None
    document_revision: int | None = Field(default=None, ge=0)
    confirmed: bool = False


class MatterUpdate(MatterFields):
    revision: int = Field(ge=0)


class Version(Input):
    revision: int = Field(ge=0)


class ProceedingInput(Version):
    kind: Literal["court", "enforcement"]
    number: str = Field(min_length=1, max_length=120)
    authority: str = Field(min_length=2, max_length=250)
    stage: str = Field(default="", max_length=200)
    status: Literal["active", "closed"] = "active"
    parent_id: EntityId | None = None
    source_document_id: EntityId | None = None
    source_document_revision: int | None = Field(default=None, ge=0)
    source_confirmed: bool = False


class DocumentInput(Version):
    document_revision: int = Field(ge=0)
    proceeding_id: EntityId | None = None
    confirmed: bool


class ActionInput(Version):
    title: str = Field(min_length=3, max_length=250)
    assignee: str = Field(default="", max_length=120)
    status: Literal["open", "in_progress", "waiting", "completed", "cancelled"] = "open"
    due_at: AwareDatetime | None = None
    due_note: str = Field(default="", max_length=500)
    proceeding_id: EntityId | None = None
    comment: str = Field(default="", max_length=2000)
    resolution: str = Field(default="", max_length=2000)


def identity(value):
    return " ".join(value.casefold().split())


class RecoveryService:
    def __init__(self, work):
        self.work, self.store = work, work.store
        with self.store.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS recovery_matters (
                    id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, request_hash TEXT NOT NULL,
                    created_by TEXT NOT NULL, title TEXT NOT NULL, company TEXT NOT NULL,
                    company_role TEXT NOT NULL, counterparty TEXT NOT NULL, account TEXT NOT NULL,
                    contract TEXT NOT NULL, owner TEXT NOT NULL, status TEXT NOT NULL, notes TEXT NOT NULL,
                    revision INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS recovery_proceedings (
                    id TEXT PRIMARY KEY, matter_id TEXT NOT NULL, kind TEXT NOT NULL,
                    number TEXT NOT NULL, authority TEXT NOT NULL, identity_key TEXT NOT NULL,
                    stage TEXT NOT NULL, status TEXT NOT NULL, parent_id TEXT, source_document_id TEXT,
                    source_document_revision INTEGER, UNIQUE(matter_id,identity_key)
                );
                CREATE TABLE IF NOT EXISTS recovery_documents (
                    matter_id TEXT NOT NULL, document_id TEXT NOT NULL, proceeding_id TEXT,
                    confirmed_by TEXT NOT NULL, confirmed_at TEXT NOT NULL, document_revision INTEGER NOT NULL,
                    PRIMARY KEY(matter_id,document_id)
                );
                CREATE INDEX IF NOT EXISTS recovery_documents_document ON recovery_documents(document_id);
                CREATE TABLE IF NOT EXISTS recovery_actions (
                    id TEXT PRIMARY KEY, matter_id TEXT NOT NULL, title TEXT NOT NULL, assignee TEXT NOT NULL,
                    status TEXT NOT NULL, due_at TEXT, due_note TEXT NOT NULL, proceeding_id TEXT,
                    comment TEXT NOT NULL, resolution TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS recovery_actions_matter ON recovery_actions(matter_id,status);
                CREATE TABLE IF NOT EXISTS recovery_audit (
                    id INTEGER PRIMARY KEY, matter_id TEXT NOT NULL, actor TEXT NOT NULL,
                    action TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS recovery_audit_matter ON recovery_audit(matter_id,id);
            """)

            if "parent_id" not in {r[1] for r in db.execute("PRAGMA table_info(recovery_proceedings)")}:
                db.execute("ALTER TABLE recovery_proceedings ADD COLUMN parent_id TEXT")

    @staticmethod
    def public(row):
        return {k: v for k, v in dict(row).items() if k not in {"request_id", "request_hash"}}

    @staticmethod
    def matter(db, matter_id):
        row = db.execute("SELECT * FROM recovery_matters WHERE id=?", (matter_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Взыскание не найдено")
        return dict(row)

    def locked(self, db, matter_id, revision, actor, role, context=True):
        db.execute("BEGIN IMMEDIATE")
        row = self.matter(db, matter_id)
        if context and role == "lawyer" and row["owner"] != actor:
            raise HTTPException(403, "Изменять карточку может её ответственный, оператор или администратор")
        if row["revision"] != revision:
            raise HTTPException(
                409, "Карточка взыскания изменилась. Обновите её; введённые данные сохранены в форме."
            )
        return row

    def audit(self, db, matter_id, actor, action, payload):
        stamp = now()
        db.execute(
            "UPDATE recovery_matters SET revision=revision+1,updated_at=? WHERE id=?", (stamp, matter_id)
        )
        db.execute(
            "INSERT INTO recovery_audit(matter_id,actor,action,payload,created_at) VALUES(?,?,?,?,?)",
            (matter_id, actor, action, json.dumps(payload, ensure_ascii=False), stamp),
        )
        return {"id": matter_id, "revision": self.matter(db, matter_id)["revision"]}

    @staticmethod
    def document(db, doc_id, revision=None):
        row = db.execute("SELECT id,revision FROM documents WHERE id=?", (doc_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Документ не найден")
        if revision is not None and row["revision"] != revision:
            raise HTTPException(409, "Документ изменился. Проверьте актуальные сведения перед привязкой.")
        return dict(row)

    @staticmethod
    def proceeding(db, matter_id, proceeding_id):
        if (
            proceeding_id
            and not db.execute(
                "SELECT 1 FROM recovery_proceedings WHERE matter_id=? AND id=?", (matter_id, proceeding_id)
            ).fetchone()
        ):
            raise HTTPException(422, "Производство не относится к этому взысканию")

    def owner(self, owner, actor, role, previous=None):
        self.work.valid_assignee(owner)
        if role == "lawyer" and owner != (previous if previous is not None else actor):
            raise HTTPException(403, "Юрист не может передать карточку другому ответственному")

    def create(self, payload, actor, role):
        self.owner(payload.owner, actor, role)
        data = payload.model_dump(mode="json")
        digest = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT * FROM recovery_matters WHERE request_id=?", (payload.request_id,)
            ).fetchone()
            if existing:
                if existing["request_hash"] != digest or existing["created_by"] != actor:
                    raise HTTPException(409, "Этот запрос создания уже использован для другой карточки")
                return {"id": existing["id"], "revision": existing["revision"]}
            if payload.document_id:
                if not payload.confirmed or payload.document_revision is None:
                    raise HTTPException(422, "Подтвердите принадлежность документа и его версию")
                self.document(db, payload.document_id, payload.document_revision)
            elif payload.document_revision is not None or payload.confirmed:
                raise HTTPException(422, "Для подтверждения нужен документ")
            matter_id, stamp = uuid.uuid4().hex, now()
            values = payload.model_dump(
                exclude={"request_id", "document_id", "document_revision", "confirmed"}
            )
            db.execute(
                "INSERT INTO recovery_matters(id,request_id,request_hash,created_by,title,company,company_role,counterparty,account,contract,owner,status,notes,revision,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (matter_id, payload.request_id, digest, actor, *values.values(), 0, stamp, stamp),
            )
            if payload.document_id:
                db.execute(
                    "INSERT INTO recovery_documents VALUES(?,?,?,?,?,?)",
                    (matter_id, payload.document_id, None, actor, stamp, payload.document_revision),
                )
            return self.audit(db, matter_id, actor, "created", data | {"request_id": None})

    def update(self, matter_id, payload, actor, role):
        with self.store.connect() as db:
            old = self.locked(db, matter_id, payload.revision, actor, role)
            self.owner(payload.owner, actor, role, old["owner"])
            values = payload.model_dump(exclude={"revision"})
            db.execute(
                "UPDATE recovery_matters SET " + ",".join(k + "=?" for k in values) + " WHERE id=?",
                [*values.values(), matter_id],
            )
            return self.audit(
                db, matter_id, actor, "updated", {"before": {k: old[k] for k in values}, "after": values}
            )

    @staticmethod
    def capacity(db, table, matter_id):
        if db.execute(f"SELECT COUNT(*) FROM {table} WHERE matter_id=?", (matter_id,)).fetchone()[0] >= 200:
            raise HTTPException(422, "В карточке допускается до 200 записей каждого вида")

    def save_proceeding(self, matter_id, proceeding_id, payload, actor, role):
        with self.store.connect() as db:
            self.locked(db, matter_id, payload.revision, actor, role)
            if proceeding_id:
                self.proceeding(db, matter_id, proceeding_id)
            else:
                self.capacity(db, "recovery_proceedings", matter_id)
            if (
                payload.kind != "court"
                and proceeding_id
                and db.execute(
                    "SELECT 1 FROM recovery_proceedings WHERE matter_id=? AND parent_id=?",
                    (matter_id, proceeding_id),
                ).fetchone()
            ):
                raise HTTPException(422, "На это дело ссылаются другие производства; его вид менять нельзя")
            if payload.parent_id:
                self.proceeding(db, matter_id, payload.parent_id)
                parent = db.execute(
                    "SELECT kind FROM recovery_proceedings WHERE id=?", (payload.parent_id,)
                ).fetchone()
                if parent["kind"] != "court":
                    raise HTTPException(422, "Основанием производства может быть судебное дело")
                cursor, visited = payload.parent_id, set()
                while cursor:
                    if cursor == proceeding_id or cursor in visited:
                        raise HTTPException(422, "Связь создаёт цикл между производствами")
                    visited.add(cursor)
                    cursor = db.execute(
                        "SELECT parent_id FROM recovery_proceedings WHERE id=?", (cursor,)
                    ).fetchone()[0]
            source_revision = None
            if payload.source_document_id:
                if not payload.source_confirmed or payload.source_document_revision is None:
                    raise HTTPException(422, "Подтвердите документ-основание и его версию")
                if not db.execute(
                    "SELECT 1 FROM recovery_documents WHERE matter_id=? AND document_id=?",
                    (matter_id, payload.source_document_id),
                ).fetchone():
                    raise HTTPException(422, "Документ-основание должен быть добавлен в это взыскание")
                source_revision = self.document(
                    db, payload.source_document_id, payload.source_document_revision
                )["revision"]
            key = json.dumps(
                [payload.kind, identity(payload.number), identity(payload.authority)], ensure_ascii=False
            )
            duplicate = db.execute(
                "SELECT id FROM recovery_proceedings WHERE matter_id=? AND identity_key=?", (matter_id, key)
            ).fetchone()
            if duplicate and duplicate["id"] != proceeding_id:
                raise HTTPException(409, "Такое производство уже есть в карточке")
            entry_id = proceeding_id or uuid.uuid4().hex
            data = payload.model_dump(
                exclude={"revision", "source_confirmed", "source_document_revision"}
            ) | {
                "identity_key": key,
                "source_document_revision": source_revision,
            }
            if proceeding_id:
                db.execute(
                    "UPDATE recovery_proceedings SET "
                    + ",".join(k + "=?" for k in data)
                    + " WHERE id=? AND matter_id=?",
                    [*data.values(), entry_id, matter_id],
                )
            else:
                db.execute(
                    "INSERT INTO recovery_proceedings(id,matter_id,"
                    + ",".join(data)
                    + ") VALUES("
                    + ",".join("?" for _ in range(len(data) + 2))
                    + ")",
                    [entry_id, matter_id, *data.values()],
                )
            return self.audit(db, matter_id, actor, "proceeding_saved", {"id": entry_id, **data})

    def link(self, matter_id, doc_id, payload, actor, role):
        with self.store.connect() as db:
            self.locked(db, matter_id, payload.revision, actor, role)
            if not payload.confirmed:
                raise HTTPException(422, "Подтвердите принадлежность документа взысканию")
            self.document(db, doc_id, payload.document_revision)
            self.proceeding(db, matter_id, payload.proceeding_id)
            old = db.execute(
                "SELECT * FROM recovery_documents WHERE matter_id=? AND document_id=?", (matter_id, doc_id)
            ).fetchone()
            if not old:
                self.capacity(db, "recovery_documents", matter_id)
            db.execute(
                "INSERT INTO recovery_documents VALUES(?,?,?,?,?,?) ON CONFLICT(matter_id,document_id) DO UPDATE SET proceeding_id=excluded.proceeding_id,confirmed_by=excluded.confirmed_by,confirmed_at=excluded.confirmed_at,document_revision=excluded.document_revision",
                (matter_id, doc_id, payload.proceeding_id, actor, now(), payload.document_revision),
            )
            return self.audit(
                db,
                matter_id,
                actor,
                "document_linked",
                {"document_id": doc_id, "before": dict(old) if old else None, "after": payload.model_dump()},
            )

    def unlink(self, matter_id, doc_id, payload, actor, role):
        with self.store.connect() as db:
            self.locked(db, matter_id, payload.revision, actor, role)
            if db.execute(
                "SELECT 1 FROM recovery_proceedings WHERE matter_id=? AND source_document_id=?",
                (matter_id, doc_id),
            ).fetchone():
                raise HTTPException(
                    409, "Документ служит основанием производства. Сначала измените его основание."
                )
            removed = db.execute(
                "DELETE FROM recovery_documents WHERE matter_id=? AND document_id=?", (matter_id, doc_id)
            ).rowcount
            if not removed:
                raise HTTPException(404, "Документ не связан с этим взысканием")
            return self.audit(db, matter_id, actor, "document_unlinked", {"document_id": doc_id})

    def save_action(self, matter_id, action_id, payload, actor, role):
        with self.store.connect() as db:
            matter = self.locked(db, matter_id, payload.revision, actor, role, context=not action_id)
            old = (
                db.execute(
                    "SELECT * FROM recovery_actions WHERE matter_id=? AND id=?", (matter_id, action_id)
                ).fetchone()
                if action_id
                else None
            )
            if action_id and not old:
                raise HTTPException(404, "Действие не найдено в этом взыскании")
            if role == "lawyer" and (payload.assignee != actor or (old and old["assignee"] != actor)):
                raise HTTPException(403, "Юрист меняет только собственное назначенное действие")
            if role == "operator" and (
                (
                    old
                    and (
                        payload.status != old["status"]
                        or payload.comment != old["comment"]
                        or payload.resolution != old["resolution"]
                    )
                )
                or (not old and (payload.status != "open" or payload.resolution or payload.comment))
            ):
                raise HTTPException(403, "Оператор меняет параметры действия; результат фиксирует юрист")
            if not old:
                self.capacity(db, "recovery_actions", matter_id)
            if not old and payload.status != "open":
                raise HTTPException(422, "Новое действие создаётся со статусом «Новое»")
            self.work.valid_assignee(payload.assignee)
            self.proceeding(db, matter_id, payload.proceeding_id)
            if payload.status != "open" and not payload.assignee:
                raise HTTPException(422, "Для работы с действием нужен ответственный")
            if payload.status in {"completed", "cancelled"} and not payload.resolution:
                raise HTTPException(422, "Укажите результат или причину отмены")
            action_id = action_id or uuid.uuid4().hex
            data = payload.model_dump(mode="json", exclude={"revision"})
            stamp = now()
            if old:
                db.execute(
                    "UPDATE recovery_actions SET "
                    + ",".join(k + "=?" for k in data)
                    + ",updated_at=? WHERE id=? AND matter_id=?",
                    [*data.values(), stamp, action_id, matter_id],
                )
            else:
                db.execute(
                    "INSERT INTO recovery_actions(id,matter_id,"
                    + ",".join(data)
                    + ",created_at,updated_at) VALUES("
                    + ",".join("?" for _ in range(len(data) + 4))
                    + ")",
                    [action_id, matter_id, *data.values(), stamp, stamp],
                )
            return self.audit(
                db,
                matter["id"],
                actor,
                "action_saved",
                {"id": action_id, "before": dict(old) if old else None, "after": data},
            )

    @staticmethod
    def rollup(db, matter_id):
        documents = db.execute(
            "SELECT COUNT(*) FROM recovery_documents WHERE matter_id=?", (matter_id,)
        ).fetchone()[0]
        kinds = dict(
            db.execute(
                "SELECT kind,COUNT(*) FROM recovery_proceedings WHERE matter_id=? GROUP BY kind", (matter_id,)
            )
        )
        rows = db.execute(
            "SELECT status,due_at FROM recovery_actions WHERE matter_id=? UNION ALL SELECT t.status,t.due_at FROM legal_tasks t JOIN recovery_documents d ON d.document_id=t.document_id WHERE d.matter_id=?",
            (matter_id, matter_id),
        ).fetchall()
        active = [r for r in rows if r["status"] not in {"completed", "cancelled"}]
        dates = [datetime.fromisoformat(r["due_at"]).astimezone(timezone.utc) for r in active if r["due_at"]]
        current = datetime.now(timezone.utc)
        return {
            "documents": documents,
            "court": kinds.get("court", 0),
            "enforcement": kinds.get("enforcement", 0),
            "open_actions": len(active),
            "overdue": sum(d < current for d in dates),
            "next_due_at": min(dates).isoformat() if dates else None,
        }

    def listing(self, query="", status="all", page=1, page_size=20, document_id=None):
        with self.store.connect() as db:
            db.execute("BEGIN")
            db.create_function("CASEFOLD", 1, str.casefold, deterministic=True)
            clauses, params = ["1=1"], []
            if query:
                clauses.append(
                    "(instr(CASEFOLD(m.title||' '||m.company||' '||m.counterparty||' '||m.account||' '||m.contract),?)>0 OR EXISTS(SELECT 1 FROM recovery_proceedings p WHERE p.matter_id=m.id AND instr(CASEFOLD(p.number||' '||p.authority),?)>0))"
                )
                params.extend([query.casefold()] * 2)
            if status != "all":
                clauses.append("m.status=?")
                params.append(status)
            if document_id:
                clauses.append(
                    "EXISTS(SELECT 1 FROM recovery_documents d WHERE d.matter_id=m.id AND d.document_id=?)"
                )
                params.append(document_id)
            where = " WHERE " + " AND ".join(clauses)
            total = db.execute("SELECT COUNT(*) FROM recovery_matters m" + where, params).fetchone()[0]
            page = min(page, max(1, (total + page_size - 1) // page_size))
            rows = db.execute(
                "SELECT m.* FROM recovery_matters m"
                + where
                + " ORDER BY m.updated_at DESC,m.id LIMIT ? OFFSET ?",
                [*params, page_size, (page - 1) * page_size],
            ).fetchall()
            return {
                "items": [self.public(r) | {"summary": self.rollup(db, r["id"])} for r in rows],
                "total": total,
                "page": page,
                "page_size": page_size,
            }

    def detail(self, matter_id):
        with self.store.connect() as db:
            db.execute("BEGIN")
            matter = self.public(self.matter(db, matter_id))
            proceedings = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM recovery_proceedings WHERE matter_id=? ORDER BY kind,number,id",
                    (matter_id,),
                )
            ]
            for entry in proceedings:
                entry.pop("identity_key")
                current = (
                    self.document(db, entry["source_document_id"]) if entry["source_document_id"] else None
                )
                entry["source_changed"] = bool(
                    current and current["revision"] != entry["source_document_revision"]
                )
            documents = []
            for row in db.execute(
                "SELECT d.id,d.filename,d.revision,d.status,d.reviewed,d.created_at,d.summary_json,json_extract(d.result,'$.fields') AS facts,json_extract(d.result,'$.issues') AS issues,l.proceeding_id,l.confirmed_by,l.confirmed_at,l.document_revision FROM recovery_documents l JOIN documents d ON d.id=l.document_id WHERE l.matter_id=? ORDER BY l.confirmed_at,d.id",
                (matter_id,),
            ):
                raw = dict(row)
                doc = {k: raw[k] for k in ("id", "filename", "revision", "status", "reviewed", "created_at")}
                doc |= json.loads(raw["summary_json"] or "{}")
                doc |= {
                    "facts": json.loads(raw["facts"] or "{}"),
                    "issues": json.loads(raw["issues"] or "[]"),
                }
                documents.append(
                    {
                        "document": doc,
                        "proceeding_id": raw["proceeding_id"],
                        "confirmed_by": raw["confirmed_by"],
                        "confirmed_at": raw["confirmed_at"],
                        "source_changed": raw["document_revision"] != raw["revision"],
                    }
                )
            tasks = [
                self.work.task_row(r)
                for r in db.execute(
                    "SELECT t.* FROM legal_tasks t JOIN recovery_documents d ON d.document_id=t.document_id WHERE d.matter_id=? ORDER BY t.due_at IS NULL,julianday(t.due_at),t.id",
                    (matter_id,),
                )
            ]
            actions = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM recovery_actions WHERE matter_id=? ORDER BY due_at IS NULL,julianday(due_at),id",
                    (matter_id,),
                )
            ]
            audit = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM recovery_audit WHERE matter_id=? ORDER BY id DESC LIMIT 101", (matter_id,)
                )
            ]
            for entry in audit:
                entry["payload"] = json.loads(entry["payload"])
            deadlines = [
                {
                    "id": a["id"],
                    "origin": origin,
                    "title": a["title"] or "Поручение по документу",
                    "document_id": a.get("document_id"),
                    "due_at": a["due_at"],
                    "due_note": a["due_note"],
                    "assignee": a["assignee"],
                    "deadline_calculation": a.get("deadline_calculation"),
                    "status": a["status"],
                }
                for origin, rows in (("action", actions), ("task", tasks))
                for a in rows
                if a["due_at"] and a["status"] not in {"completed", "cancelled"}
            ]
            deadlines.sort(
                key=lambda d: (datetime.fromisoformat(d["due_at"]).astimezone(timezone.utc), d["id"])
            )
            return matter | {
                "summary": self.rollup(db, matter_id),
                "proceedings": proceedings,
                "documents": documents,
                "tasks": tasks,
                "actions": actions,
                "deadlines": deadlines,
                "audit": audit[:100],
                "audit_truncated": len(audit) > 100,
            }


def recovery_router(work):
    router, service = APIRouter(prefix="/api/recoveries", tags=["recoveries"]), RecoveryService(work)

    @router.get("")
    def listing(
        query: str = Query(default="", max_length=200),
        status: Literal["all", "active", "on_hold", "closed"] = "all",
        page: int = Query(default=1, ge=1, le=100000),
        page_size: int = Query(default=20, ge=1, le=100),
        document_id: EntityId | None = None,
    ):
        return service.listing(query, status, page, page_size, document_id)

    @router.post("", status_code=201)
    def create(payload: MatterCreate, request: Request):
        return service.create(payload, request.state.actor, request.state.role)

    @router.get("/{matter_id}")
    def detail(matter_id: EntityId):
        return service.detail(matter_id)

    @router.put("/{matter_id}")
    def update(matter_id: EntityId, payload: MatterUpdate, request: Request):
        return service.update(matter_id, payload, request.state.actor, request.state.role)

    @router.post("/{matter_id}/proceedings")
    @router.put("/{matter_id}/proceedings/{proceeding_id}")
    def proceeding(
        matter_id: EntityId, payload: ProceedingInput, request: Request, proceeding_id: EntityId | None = None
    ):
        return service.save_proceeding(
            matter_id, proceeding_id, payload, request.state.actor, request.state.role
        )

    @router.put("/{matter_id}/documents/{doc_id}")
    def link(matter_id: EntityId, doc_id: EntityId, payload: DocumentInput, request: Request):
        return service.link(matter_id, doc_id, payload, request.state.actor, request.state.role)

    @router.delete("/{matter_id}/documents/{doc_id}")
    def unlink(matter_id: EntityId, doc_id: EntityId, payload: Version, request: Request):
        return service.unlink(matter_id, doc_id, payload, request.state.actor, request.state.role)

    @router.post("/{matter_id}/actions")
    @router.put("/{matter_id}/actions/{action_id}")
    def action(
        matter_id: EntityId, payload: ActionInput, request: Request, action_id: EntityId | None = None
    ):
        return service.save_action(matter_id, action_id, payload, request.state.actor, request.state.role)

    return router
