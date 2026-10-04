"""Legal assignments and explicit document links preserve extraction as evidence."""

import json
import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.store import Store, now


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: str
    assignee: str = Field(default="", max_length=120)
    due_at: AwareDatetime | None = None


class TaskUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    assignee: str | None = Field(default=None, max_length=120)
    status: Literal["open", "in_progress", "completed"] | None = None
    comment: str | None = Field(default=None, max_length=3000)
    resolution: str | None = Field(default=None, max_length=3000)
    due_at: AwareDatetime | None = None


class LinkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str
    target_id: str
    relation: Literal["same_case", "related"] = "same_case"


class WorkService:
    def __init__(self, store: Store, assignees: set[str] | None = None):
        self.store = store
        self.assignees = assignees
        with store.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS legal_tasks (
                    id TEXT PRIMARY KEY, document_id TEXT NOT NULL UNIQUE,
                    assignee TEXT NOT NULL, status TEXT NOT NULL, comment TEXT NOT NULL,
                    resolution TEXT NOT NULL, due_at TEXT, revision INTEGER NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS document_links (
                    source_id TEXT NOT NULL, target_id TEXT NOT NULL, relation TEXT NOT NULL,
                    actor TEXT NOT NULL, created_at TEXT NOT NULL,
                    PRIMARY KEY(source_id,target_id)
                );
            """)

    def document(self, document_id):
        row = self.store.get(document_id)
        if not row:
            raise HTTPException(404, "Документ не найден")
        return row

    def audit(self, db, document_id, action, actor, payload):
        db.execute(
            "INSERT INTO audit(document_id,created_at,action,payload) VALUES(?,?,?,?)",
            (document_id, now(), action, json.dumps({"actor": actor, **payload}, ensure_ascii=False)),
        )

    def tasks(self, assignee=None, status=None):
        clauses, params = [], []
        for key, value in (("assignee", assignee), ("status", status)):
            if value is not None:
                clauses.append(key + "=?")
                params.append(value)
        with self.store.connect() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM legal_tasks"
                    + (" WHERE " + " AND ".join(clauses) if clauses else "")
                    + " ORDER BY updated_at DESC LIMIT 200",
                    params,
                )
            ]

    def valid_assignee(self, name):
        if name and self.assignees is not None and name not in self.assignees:
            raise HTTPException(422, "Выберите зарегистрированного юриста или администратора")

    def create(self, payload, actor):
        self.valid_assignee(payload.assignee)
        row = self.document(payload.document_id)
        if not row["result"] or not row["result"]["needs_lawyer"]:
            raise HTTPException(409, "Документ не направлен на юридическую проверку")
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT * FROM legal_tasks WHERE document_id=?", (payload.document_id,)
            ).fetchone()
            if existing:
                return dict(existing)
            task_id = uuid.uuid4().hex
            stamp = now()
            db.execute(
                "INSERT INTO legal_tasks VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    task_id,
                    payload.document_id,
                    payload.assignee,
                    "open",
                    "",
                    "",
                    payload.due_at.isoformat() if payload.due_at else None,
                    0,
                    stamp,
                    stamp,
                ),
            )
            self.audit(
                db,
                payload.document_id,
                "task_created",
                actor,
                {"task_id": task_id, "assignee": payload.assignee},
            )
            return dict(db.execute("SELECT * FROM legal_tasks WHERE id=?", (task_id,)).fetchone())

    def update(self, task_id, payload, actor, role):
        changes = payload.model_dump(mode="json", exclude_unset=True)
        changes.pop("revision")
        if role == "operator" and set(changes) - {"assignee", "due_at"}:
            raise HTTPException(403, "Оператор может назначать ответственного и срок")
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM legal_tasks WHERE id=?", (task_id,)).fetchone()
            if not row:
                raise HTTPException(404, "Задание не найдено")
            if role == "lawyer" and (row["assignee"] != actor or "assignee" in changes):
                raise HTTPException(403, "Доступно только собственное назначенное задание")
            if row["revision"] != payload.revision:
                raise HTTPException(409, "Задание изменено другим сотрудником")
            updated = dict(row) | changes
            self.valid_assignee(updated["assignee"])
            if any(updated[k] is None for k in ("assignee", "status", "comment", "resolution")):
                raise HTTPException(422, "Поля задания не могут быть null")
            if updated["status"] != "open" and not updated["assignee"].strip():
                raise HTTPException(422, "Для работы с заданием требуется ответственный")
            if updated["status"] == "completed" and not updated["resolution"].strip():
                raise HTTPException(422, "Укажите результат юридической работы")
            db.execute(
                "UPDATE legal_tasks SET assignee=?,status=?,comment=?,resolution=?,due_at=?,revision=revision+1,updated_at=? WHERE id=?",
                (
                    updated["assignee"],
                    updated["status"],
                    updated["comment"],
                    updated["resolution"],
                    updated["due_at"],
                    now(),
                    task_id,
                ),
            )
            self.audit(
                db, row["document_id"], "task_updated", actor, {"task_id": task_id, "changes": changes}
            )
            return dict(db.execute("SELECT * FROM legal_tasks WHERE id=?", (task_id,)).fetchone())

    @staticmethod
    def case_numbers(row):
        fields = (row.get("result") or {}).get("fields", {})
        return {
            " ".join(str(fields[key]["value"]).casefold().split())
            for key in ("дело_номер", "IdDeloNo")
            if key in fields and fields[key]["value"] and fields[key]["status"] in ("extracted", "corrected")
        }

    def related(self, document_id):
        row = self.document(document_id)
        numbers = self.case_numbers(row)
        candidates = []
        for other in self.store.completed():
            if other["id"] == document_id:
                continue
            other["result"] = json.loads(other["result"])
            shared = numbers & self.case_numbers(other)
            if shared:
                candidates.append(
                    {
                        "document_id": other["id"],
                        "filename": other["filename"],
                        "case_numbers": sorted(shared),
                        "status": "candidate",
                        "requires_confirmation": True,
                    }
                )
        with self.store.connect() as db:
            links = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM document_links WHERE source_id=? OR target_id=?",
                    (document_id, document_id),
                )
            ]
        return {"document_id": document_id, "candidates": candidates, "confirmed_links": links}

    def unlink(self, payload, actor):
        source, target = sorted((payload.source_id, payload.target_id))
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            deleted = db.execute(
                "DELETE FROM document_links WHERE source_id=? AND target_id=?", (source, target)
            ).rowcount
            if deleted:
                for document_id in (source, target):
                    self.audit(
                        db,
                        document_id,
                        "document_unlinked",
                        actor,
                        {"source_id": source, "target_id": target},
                    )
        return {"deleted": bool(deleted)}

    def case_view(self, document_id):
        self.document(document_id)
        members, frontier = {document_id}, [document_id]
        with self.store.connect() as db:
            while frontier and len(members) < 200:
                current = frontier.pop()
                for link in db.execute(
                    "SELECT source_id,target_id FROM document_links WHERE relation='same_case' AND (source_id=? OR target_id=?)",
                    (current, current),
                ):
                    for other in link:
                        if other not in members:
                            members.add(other)
                            frontier.append(other)
        documents, values = [], {}
        for member in sorted(members):
            row = self.document(member)
            result = row["result"] or {}
            fields = result.get("fields", {})
            date = next(
                (fields[k]["value"] for k in ("DocDate", "дело_дата") if fields.get(k, {}).get("value")), None
            )
            documents.append(
                {
                    "id": member,
                    "filename": row["filename"],
                    "document_type": result.get("document_type"),
                    "date": date,
                    "fields": fields,
                }
            )
            for category, keys in {"debtor": ("фио", "DbtrName"), "principal": ("дз_осн", "rub_deb")}.items():
                for key in keys:
                    field = fields.get(key, {})
                    if field.get("value") is not None and field.get("status") in ("extracted", "corrected"):
                        values.setdefault(category, []).append(
                            {"document_id": member, "field": key, "value": field["value"]}
                        )
        documents.sort(key=lambda row: (str(row["date"] or "9999"), row["id"]))
        differences = {
            key: entries
            for key, entries in values.items()
            if len({str(e["value"]).casefold() for e in entries}) > 1
        }
        return {
            "documents": documents,
            "differences": differences,
            "requires_review": bool(differences),
            "truncated": bool(frontier),
            "note": "Расхождения могут отражать изменение долга; исходные значения не заменяются.",
        }

    def link(self, payload, actor):
        if payload.source_id == payload.target_id:
            raise HTTPException(422, "Нельзя связать документ с самим собой")
        self.document(payload.source_id)
        self.document(payload.target_id)
        source, target = sorted((payload.source_id, payload.target_id))
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT * FROM document_links WHERE source_id=? AND target_id=?", (source, target)
            ).fetchone()
            if existing and existing["relation"] != payload.relation:
                raise HTTPException(409, "Связь уже существует с другим назначением")
            if not existing:
                db.execute(
                    "INSERT INTO document_links VALUES(?,?,?,?,?)",
                    (source, target, payload.relation, actor, now()),
                )
                for document_id in (source, target):
                    self.audit(
                        db,
                        document_id,
                        "document_linked",
                        actor,
                        {"source_id": source, "target_id": target, "relation": payload.relation},
                    )
            return dict(
                db.execute(
                    "SELECT * FROM document_links WHERE source_id=? AND target_id=?", (source, target)
                ).fetchone()
            )


def work_router(service):
    router = APIRouter()

    @router.get("/api/legal-tasks")
    def tasks(assignee: str | None = None, status: str | None = None):
        return service.tasks(assignee, status)

    @router.post("/api/legal-tasks", status_code=201)
    def create(payload: TaskCreate, request: Request):
        return service.create(payload, request.state.actor)

    @router.patch("/api/legal-tasks/{task_id}")
    def update(task_id: str, payload: TaskUpdate, request: Request):
        return service.update(task_id, payload, request.state.actor, request.state.role)

    @router.get("/api/documents/{document_id}/related")
    def related(document_id: str):
        return service.related(document_id)

    @router.get("/api/documents/{document_id}/case")
    def case_view(document_id: str):
        return service.case_view(document_id)

    @router.delete("/api/document-links")
    def unlink(payload: LinkCreate, request: Request):
        return service.unlink(payload, request.state.actor)

    @router.post("/api/document-links", status_code=201)
    def link(payload: LinkCreate, request: Request):
        return service.link(payload, request.state.actor)

    return router
