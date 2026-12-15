"""Legal assignments and explicit document links preserve extraction as evidence."""

import json
import uuid
from contextlib import nullcontext
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.deadlines import DeadlineInput, calculate_deadline
from app.store import Store, now

TaskStatus = Literal["open", "in_progress", "waiting", "completed"]
Priority = Literal["low", "normal", "high", "urgent"]
TaskKind = Literal["review", "objection", "claim", "enforcement", "other"]


class ChecklistItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    label: str = Field(min_length=1, max_length=300)
    done: bool = False
    required: bool = True


class TaskFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("checklist", check_fields=False)
    @classmethod
    def unique_checklist(cls, items):
        if items is not None and len({item.id for item in items}) != len(items):
            raise ValueError("Пункты проверки должны иметь разные идентификаторы")
        return items

    @field_validator("tags", check_fields=False)
    @classmethod
    def clean_tags(cls, items):
        if items is None:
            return None
        cleaned = list(dict.fromkeys(item.strip() for item in items if item.strip()))
        if any(len(item) > 40 for item in cleaned):
            raise ValueError("Метка не может быть длиннее 40 символов")
        return cleaned


class TaskCreate(TaskFields):
    model_config = ConfigDict(extra="forbid")
    document_id: str
    assignee: str = Field(default="", max_length=120)
    due_at: AwareDatetime | None = None
    title: str = Field(default="", max_length=200)
    kind: TaskKind = "review"
    priority: Priority = "normal"
    tags: list[str] = Field(default_factory=list, max_length=12)
    checklist: list[ChecklistItem] = Field(default_factory=list, max_length=30)
    reason: str = Field(default="", max_length=1500)
    due_note: str = Field(default="", max_length=500)
    deadline: DeadlineInput | None = None


class TaskUpdate(TaskFields):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    assignee: str | None = Field(default=None, max_length=120)
    status: TaskStatus | None = None
    comment: str | None = Field(default=None, max_length=3000)
    resolution: str | None = Field(default=None, max_length=3000)
    due_at: AwareDatetime | None = None
    title: str | None = Field(default=None, max_length=200)
    kind: TaskKind | None = None
    priority: Priority | None = None
    tags: list[str] | None = Field(default=None, max_length=12)
    checklist: list[ChecklistItem] | None = Field(default=None, max_length=30)
    due_note: str | None = Field(default=None, max_length=500)
    deadline: DeadlineInput | None = None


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
            columns = {r[1] for r in db.execute("PRAGMA table_info(legal_tasks)")}
            for name, default in {
                "title": "''",
                "kind": "'review'",
                "priority": "'normal'",
                "tags": "'[]'",
                "checklist": "'[]'",
                "reason": "''",
                "due_note": "''",
                "deadline_calculation": "'null'",
            }.items():
                if name not in columns:
                    db.execute(f"ALTER TABLE legal_tasks ADD COLUMN {name} TEXT NOT NULL DEFAULT {default}")
            db.execute("CREATE INDEX IF NOT EXISTS legal_tasks_status_due ON legal_tasks(status,due_at)")

    @staticmethod
    def task_row(row):
        value = dict(row)
        for key in ("tags", "checklist", "deadline_calculation"):
            value[key] = json.loads(value[key])
        return value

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
                self.task_row(r)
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

    def create(self, payload, actor, role="admin", *, transaction=None):
        self.valid_assignee(payload.assignee)
        if role == "operator" and any(item.done for item in payload.checklist):
            raise HTTPException(403, "Оператор создаёт список проверки без отметок о выполнении")
        row = self.document(payload.document_id)
        if not row["result"]:
            raise HTTPException(409, "Дождитесь обработки документа")
        with nullcontext(transaction) if transaction is not None else self.store.connect() as db:
            if transaction is None:
                db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT * FROM legal_tasks WHERE document_id=?", (payload.document_id,)
            ).fetchone()
            if existing:
                return self.task_row(existing)
            if not row["result"]["needs_lawyer"] and len(payload.reason.strip()) < 3:
                raise HTTPException(409, "Укажите основание ручного поручения юристу")
            task_id = uuid.uuid4().hex
            stamp = now()
            calculation = calculate_deadline(payload.deadline, for_save=True) if payload.deadline else None
            if calculation and payload.due_at is not None:
                raise HTTPException(422, "Передайте либо автоматический расчёт, либо ручной срок")
            due_at = (
                calculation["due_at"]
                if calculation
                else (payload.due_at.isoformat() if payload.due_at else None)
            )
            db.execute(
                "INSERT INTO legal_tasks(id,document_id,assignee,status,comment,resolution,due_at,revision,created_at,updated_at,title,kind,priority,tags,checklist,reason,due_note,deadline_calculation) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    task_id,
                    payload.document_id,
                    payload.assignee,
                    "open",
                    "",
                    "",
                    due_at,
                    0,
                    stamp,
                    stamp,
                    payload.title,
                    payload.kind,
                    payload.priority,
                    json.dumps(payload.tags, ensure_ascii=False),
                    json.dumps([item.model_dump() for item in payload.checklist], ensure_ascii=False),
                    payload.reason,
                    payload.due_note,
                    json.dumps(calculation, ensure_ascii=False),
                ),
            )
            self.audit(
                db,
                payload.document_id,
                "task_created",
                actor,
                {
                    "task_id": task_id,
                    **payload.model_dump(mode="json", exclude={"document_id"}),
                    "due_at": due_at,
                    "deadline_calculation": calculation,
                },
            )
            return self.task_row(db.execute("SELECT * FROM legal_tasks WHERE id=?", (task_id,)).fetchone())

    def update(self, task_id, payload, actor, role, *, transaction=None):
        changes = payload.model_dump(mode="json", exclude_unset=True)
        changes.pop("revision")
        if role == "operator" and set(changes) - {
            "assignee",
            "due_at",
            "due_note",
            "deadline",
            "title",
            "kind",
            "priority",
            "tags",
        }:
            raise HTTPException(403, "Оператор может менять параметры поручения, ответственного и срок")
        with nullcontext(transaction) if transaction is not None else self.store.connect() as db:
            if transaction is None:
                db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM legal_tasks WHERE id=?", (task_id,)).fetchone()
            if not row:
                raise HTTPException(404, "Задание не найдено")
            if role == "lawyer" and (row["assignee"] != actor or "assignee" in changes):
                raise HTTPException(403, "Доступно только собственное назначенное задание")
            if row["revision"] != payload.revision:
                raise HTTPException(409, "Задание изменено другим сотрудником")
            if "deadline" in changes:
                changes.pop("deadline")
                calculation = (
                    calculate_deadline(payload.deadline, for_save=True) if payload.deadline else None
                )
                if calculation and "due_at" in changes:
                    raise HTTPException(422, "Передайте либо автоматический расчёт, либо ручной срок")
                changes["deadline_calculation"] = calculation
                if calculation:
                    changes["due_at"] = calculation["due_at"]
            elif "due_at" in changes and row["deadline_calculation"] != "null":
                old_due = datetime.fromisoformat(row["due_at"]) if row["due_at"] else None
                new_due = datetime.fromisoformat(changes["due_at"]) if changes["due_at"] else None
                if old_due != new_due:
                    # Existing clients can still edit a manual deadline, with an audited mode change.
                    changes["deadline_calculation"] = None
            updated = self.task_row(row) | changes
            self.valid_assignee(updated["assignee"])
            if any(
                updated[k] is None
                for k in (
                    "assignee",
                    "status",
                    "comment",
                    "resolution",
                    "title",
                    "kind",
                    "priority",
                    "tags",
                    "checklist",
                    "due_note",
                )
            ):
                raise HTTPException(422, "Поля задания не могут быть null")
            if updated["status"] != "open" and not updated["assignee"].strip():
                raise HTTPException(422, "Для работы с заданием требуется ответственный")
            if updated["status"] == "completed" and not updated["resolution"].strip():
                raise HTTPException(422, "Укажите результат юридической работы")
            if updated["status"] == "completed" and any(
                item["required"] and not item["done"] for item in updated["checklist"]
            ):
                raise HTTPException(422, "Завершите обязательные пункты проверки")
            db.execute(
                "UPDATE legal_tasks SET assignee=?,status=?,comment=?,resolution=?,due_at=?,due_note=?,title=?,kind=?,priority=?,tags=?,checklist=?,deadline_calculation=?,revision=revision+1,updated_at=? WHERE id=?",
                (
                    updated["assignee"],
                    updated["status"],
                    updated["comment"],
                    updated["resolution"],
                    updated["due_at"],
                    updated["due_note"],
                    updated["title"],
                    updated["kind"],
                    updated["priority"],
                    json.dumps(updated["tags"], ensure_ascii=False),
                    json.dumps(updated["checklist"], ensure_ascii=False),
                    json.dumps(updated["deadline_calculation"], ensure_ascii=False),
                    now(),
                    task_id,
                ),
            )
            self.audit(
                db, row["document_id"], "task_updated", actor, {"task_id": task_id, "changes": changes}
            )
            return self.task_row(db.execute("SELECT * FROM legal_tasks WHERE id=?", (task_id,)).fetchone())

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
        return service.create(payload, request.state.actor, request.state.role)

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
