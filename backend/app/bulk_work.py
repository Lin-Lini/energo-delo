"""Previewed, revision-checked bulk assignments with durable retry results."""

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.legal_workspace import PRESETS
from app.store import now
from app.work_items import Priority, TaskCreate, TaskKind, TaskUpdate


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: str = Field(min_length=1, max_length=64)
    task_id: str | None = Field(max_length=64)
    revision: int | None = Field(ge=0)

    @model_validator(mode="after")
    def paired(self):
        if (self.task_id is None) != (self.revision is None):
            raise ValueError("Передайте идентификатор и ревизию поручения вместе")
        return self


class BulkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    selections: list[Selection] = Field(min_length=1, max_length=100)
    assignee: str | None = Field(default=None, max_length=120)
    priority: Priority | None = None
    kind: TaskKind | None = None
    add_tags: list[str] = Field(default_factory=list, max_length=12)
    due_mode: Literal["keep", "set", "clear"] = "keep"
    due_at: AwareDatetime | None = None
    due_note: str = Field(default="", max_length=500)
    create_missing: bool = False
    new_title: str = Field(default="", max_length=200)
    reason: str = Field(default="", max_length=1500)
    checklist_preset: Literal["basic", "enforcement", "empty"] = "basic"

    @model_validator(mode="after")
    def coherent(self):
        if len({s.document_id for s in self.selections}) != len(self.selections):
            raise ValueError("Документы в выборе не должны повторяться")
        self.add_tags = list(dict.fromkeys(t.strip() for t in self.add_tags if t.strip()))
        if any(len(t) > 40 for t in self.add_tags):
            raise ValueError("Метка не может быть длиннее 40 символов")
        if (self.due_mode == "set") != (self.due_at is not None):
            raise ValueError("Дата внутреннего срока требуется только в режиме «Установить»")
        if self.due_mode != "keep" and len(self.due_note) < 3:
            raise ValueError("Укажите основание изменения внутреннего срока")
        if self.due_mode == "keep" and self.due_note:
            raise ValueError("Основание срока передаётся вместе с изменением срока")
        if not (
            self.create_missing
            or self.assignee is not None
            or self.priority
            or self.kind
            or self.add_tags
            or self.due_mode != "keep"
        ):
            raise ValueError("Выберите хотя бы одно изменение")
        return self


class BulkWork:
    def __init__(self, work):
        self.work = work
        with work.store.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS legal_bulk_plans (
                id TEXT PRIMARY KEY, actor TEXT NOT NULL, created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL, request_json TEXT NOT NULL,
                preview_json TEXT NOT NULL, result_json TEXT)""")

    @staticmethod
    def allowed(role):
        if role not in {"operator", "admin"}:
            raise HTTPException(403, "Пакетные назначения доступны оператору и администратору")

    def prepare(self, db, selection, payload):
        entry = {
            "document_id": selection.document_id,
            "filename": selection.document_id,
            "status": "blocked",
            "action": None,
            "changes": {},
            "message": "",
        }
        doc = db.execute(
            "SELECT filename,result FROM documents WHERE id=?", (selection.document_id,)
        ).fetchone()
        if not doc:
            return entry | {"message": "Документ не найден"}
        entry["filename"] = doc["filename"]
        if not doc["result"]:
            return entry | {"message": "Документ ещё не обработан"}
        row = db.execute("SELECT * FROM legal_tasks WHERE document_id=?", (selection.document_id,)).fetchone()
        task = self.work.task_row(row) if row else None
        if (task["id"] if task else None) != selection.task_id or (
            task["revision"] if task else None
        ) != selection.revision:
            return entry | {"message": "Поручение изменилось. Обновите выбор и создайте новый просмотр."}
        if task and task["status"] == "completed":
            return entry | {"message": "Завершённые поручения меняются по одному"}
        if task and task["deadline_calculation"] and payload.due_mode != "keep":
            return entry | {
                "message": "Процессуальный срок защищён. Его исходное событие меняется в карточке."
            }
        if not task and not payload.create_missing:
            return entry | {"message": "Поручения нет; создание новых не выбрано"}
        changes = {
            key: getattr(payload, key)
            for key in ("assignee", "priority", "kind")
            if getattr(payload, key) is not None
        }
        if payload.add_tags:
            tags = list(dict.fromkeys([*(task["tags"] if task else []), *payload.add_tags]))
            if len(tags) > 12:
                return entry | {"message": "Получится больше 12 меток. Уточните их в карточке."}
            changes["tags"] = tags
        if payload.due_mode != "keep":
            changes.update(
                due_at=payload.due_at.isoformat() if payload.due_at else None, due_note=payload.due_note
            )
        if task:
            if task["status"] != "open" and changes.get("assignee", task["assignee"]) == "":
                return entry | {"message": "У работающего поручения нельзя снять ответственного"}
            changes = {k: v for k, v in changes.items() if task[k] != v}
            if not changes:
                return entry | {"status": "unchanged", "message": "Параметры уже совпадают"}
            command = TaskUpdate(revision=selection.revision, **changes)
            action = "update"
        else:
            if not json.loads(doc["result"])["needs_lawyer"] and len(payload.reason) < 3:
                return entry | {"message": "Нужно основание ручного поручения юристу"}
            checklist = next(p["items"] for p in PRESETS if p["id"] == payload.checklist_preset)
            command = TaskCreate(
                document_id=selection.document_id,
                title=payload.new_title or ("Проверить: " + doc["filename"])[:200],
                checklist=checklist,
                reason=payload.reason,
                **changes,
            )
            changes = command.model_dump(
                mode="json", include={"assignee", "priority", "kind", "title", "tags", "due_at", "due_note"}
            )
            action = "create"
        return entry | {
            "status": "ready",
            "action": action,
            "message": "Готово к применению",
            "changes": {k: {"before": task[k] if task else None, "after": v} for k, v in changes.items()},
            "command": command,
        }

    @staticmethod
    def public(entry):
        return {k: v for k, v in entry.items() if k != "command"}

    def preview(self, payload, actor, role):
        self.allowed(role)
        if payload.assignee is not None:
            self.work.valid_assignee(payload.assignee)
        plan_id = uuid.uuid4().hex
        expires = (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()
        with self.work.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            entries = [self.public(self.prepare(db, s, payload)) for s in payload.selections]
            preview = {
                "id": plan_id,
                "expires_at": expires,
                "entries": entries,
                "ready": sum(e["status"] == "ready" for e in entries),
            }
            db.execute(
                "INSERT INTO legal_bulk_plans VALUES(?,?,?,?,?,?,NULL)",
                (
                    plan_id,
                    actor,
                    now(),
                    expires,
                    payload.model_dump_json(),
                    json.dumps(preview, ensure_ascii=False),
                ),
            )
        return preview

    def load(self, db, plan_id, actor, role):
        self.allowed(role)
        row = db.execute("SELECT * FROM legal_bulk_plans WHERE id=?", (plan_id,)).fetchone()
        if not row or row["actor"] != actor:
            raise HTTPException(404, "Пакетная операция не найдена")
        return row

    def get(self, plan_id, actor, role):
        with self.work.store.connect() as db:
            row = self.load(db, plan_id, actor, role)
            return {
                "preview": json.loads(row["preview_json"]),
                "result": json.loads(row["result_json"]) if row["result_json"] else None,
            }

    def apply(self, plan_id, actor, role):
        with self.work.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self.load(db, plan_id, actor, role)
            if row["result_json"]:
                return json.loads(row["result_json"])
            if datetime.fromisoformat(row["expires_at"]) < datetime.now(timezone.utc):
                raise HTTPException(409, "Предварительный просмотр устарел. Создайте новый.")
            payload = BulkRequest.model_validate_json(row["request_json"])
            if payload.assignee is not None:
                self.work.valid_assignee(payload.assignee)
            preview = json.loads(row["preview_json"])
            entries = []
            for selected, planned in zip(payload.selections, preview["entries"], strict=True):
                if planned["status"] != "ready":
                    entries.append(planned)
                    continue
                entry = self.prepare(db, selected, payload)
                if entry["status"] != "ready":
                    entries.append(self.public(entry))
                    continue
                db.execute("SAVEPOINT bulk_item")
                try:
                    if entry["action"] == "create":
                        task = self.work.create(entry["command"], actor, role, transaction=db)
                    else:
                        task = self.work.update(
                            selected.task_id, entry["command"], actor, role, transaction=db
                        )
                    self.work.audit(
                        db,
                        selected.document_id,
                        "task_bulk_applied",
                        actor,
                        {"operation_id": plan_id, "task_id": task["id"], "action": entry["action"]},
                    )
                except HTTPException as error:
                    db.execute("ROLLBACK TO bulk_item")
                    entry = self.public(entry) | {"status": "blocked", "message": str(error.detail)}
                else:
                    entry = self.public(entry) | {
                        "status": "applied",
                        "message": "Применено",
                        "task_id": task["id"],
                        "revision": task["revision"],
                    }
                db.execute("RELEASE bulk_item")
                entries.append(entry)
            result = {
                "id": plan_id,
                "completed_at": now(),
                "entries": entries,
                "applied": sum(e["status"] == "applied" for e in entries),
            }
            db.execute(
                "UPDATE legal_bulk_plans SET result_json=? WHERE id=?",
                (json.dumps(result, ensure_ascii=False), plan_id),
            )
        return result


def bulk_router(work):
    router = APIRouter()
    service = BulkWork(work)

    @router.post("/api/legal-bulk/preview")
    def preview(payload: BulkRequest, request: Request):
        return service.preview(payload, request.state.actor, request.state.role)

    @router.get("/api/legal-bulk/{plan_id}")
    def get(plan_id: str, request: Request):
        return service.get(plan_id, request.state.actor, request.state.role)

    @router.post("/api/legal-bulk/{plan_id}/apply")
    def apply(plan_id: str, request: Request):
        return service.apply(plan_id, request.state.actor, request.state.role)

    return router
