"""A paginated lawyer queue over documents and revision-controlled assignments."""

import csv
import io
import json
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from app.export import safe_cell
from app.work_items import Priority, TaskKind, TaskStatus

PRIORITIES = {"low": "Низкий", "normal": "Обычный", "high": "Высокий", "urgent": "Срочный"}
KINDS = {
    "review": "Проверка документа",
    "objection": "Возражения",
    "claim": "Исковая работа",
    "enforcement": "Исполнительное производство",
    "other": "Другое",
}
STATUSES = {"open": "Новое", "in_progress": "В работе", "waiting": "Ожидание", "completed": "Завершено"}
PRESETS = [
    {
        "id": "basic",
        "label": "Проверка судебного документа",
        "items": [
            {"id": "source", "label": "Сверить реквизиты с оригиналом", "required": True, "done": False},
            {
                "id": "amounts",
                "label": "Проверить суммы и их роли: долг, пени, пошлина",
                "required": True,
                "done": False,
            },
            {
                "id": "dates",
                "label": "Проверить даты акта и событий по источникам",
                "required": True,
                "done": False,
            },
            {
                "id": "conclusion",
                "label": "Записать вывод и следующее действие",
                "required": True,
                "done": False,
            },
        ],
    },
    {
        "id": "enforcement",
        "label": "Проверка документов ФССП",
        "items": [
            {
                "id": "parties",
                "label": "Сверить должника и номер производства",
                "required": True,
                "done": False,
            },
            {
                "id": "act",
                "label": "Проверить вид постановления и дату по оригиналу",
                "required": True,
                "done": False,
            },
            {
                "id": "balance",
                "label": "Сопоставить суммы с судебным документом",
                "required": True,
                "done": False,
            },
            {
                "id": "next",
                "label": "Зафиксировать следующее действие и ответственного",
                "required": True,
                "done": False,
            },
        ],
    },
    {"id": "empty", "label": "Свой список проверки", "items": []},
]
FACT_KEYS = (
    "дело_номер",
    "IdDeloNo",
    "дело_дата",
    "IdDeloDate",
    "DocDate",
    "фио",
    "DbtrName",
    "дз_осн",
    "rub_deb",
    "дз_пени",
    "rub_peni",
    "дз_пошлина",
    "rub_poshlina",
    "IpNo",
)
BASE = """FROM documents d LEFT JOIN legal_tasks t ON t.document_id=d.id
    WHERE d.result IS NOT NULL AND
    (COALESCE(json_extract(d.summary_json,'$.needs_lawyer'),0)=1 OR d.status='review' OR t.id IS NOT NULL)"""


class QueueFilters(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(default="", max_length=200)
    status: TaskStatus | Literal["all", "unassigned", "active"] = "active"
    assignee: str = Field(default="all", max_length=120)
    priority: Priority | Literal["all"] = "all"
    kind: TaskKind | Literal["all"] = "all"
    due: Literal["all", "overdue", "week", "none"] = "all"
    tag: str = Field(default="", max_length=40)
    document_type: str = Field(default="all", max_length=40)
    only_issues: bool = False
    sort: Literal["priority", "due", "newest"] = "priority"
    page: int = Field(default=1, ge=1, le=1000000)
    page_size: int = Field(default=20, ge=1, le=100)
    document_id: str = Field(default="", max_length=64)


def constraints(filters):
    parts, args = [], []
    if filters.document_id:
        parts.append("d.id=?")
        args.append(filters.document_id)
    if filters.status == "unassigned":
        parts.append("t.id IS NULL")
    elif filters.status == "active":
        parts.append("(t.id IS NULL OR t.status!='completed')")
    elif filters.status != "all":
        parts.append("t.status=?")
        args.append(filters.status)
    if filters.assignee == "unassigned":
        parts.append("COALESCE(t.assignee,'')=''")
    elif filters.assignee != "all":
        parts.append("t.assignee=?")
        args.append(filters.assignee)
    for key in ("priority", "kind"):
        value = getattr(filters, key)
        if value != "all":
            parts.append(f"COALESCE(t.{key},?)=?")
            args.extend(["normal" if key == "priority" else "review", value])
    if filters.tag:
        parts.append("EXISTS(SELECT 1 FROM json_each(COALESCE(t.tags,'[]')) WHERE CASEFOLD(value)=?)")
        args.append(filters.tag.casefold())
    if filters.document_type != "all":
        parts.append("json_extract(d.summary_json,'$.document_type')=?")
        args.append(filters.document_type)
    if filters.only_issues:
        parts.append("COALESCE(json_extract(d.summary_json,'$.issue_count'),0)>0")
    if filters.due == "none":
        parts.append("t.due_at IS NULL")
    elif filters.due in ("overdue", "week"):
        parts.append("t.status!='completed' AND t.due_at IS NOT NULL")
        parts.append(
            "julianday(t.due_at)<julianday('now')"
            if filters.due == "overdue"
            else "julianday(t.due_at) BETWEEN julianday('now') AND julianday('now','+7 days')"
        )
    if filters.query:
        expressions = ["d.filename", "t.title", "t.comment", "t.resolution", "t.reason", "t.tags"]
        expressions += [
            f"json_extract(d.result,'$.fields.\"{key}\".value')"
            for key in ("дело_номер", "IdDeloNo", "фио", "DbtrName", "IpNo")
        ]
        parts.append(
            "("
            + " OR ".join(f"instr(CASEFOLD(COALESCE(CAST({expr} AS TEXT),'')),?)>0" for expr in expressions)
            + ")"
        )
        args.extend([filters.query.casefold()] * len(expressions))
    return (" AND " + " AND ".join(parts) if parts else ""), args


class LegalWorkspace:
    def __init__(self, work):
        self.work = work

    def fetch(self, filters, export=False):
        suffix, args = constraints(filters)
        base = (
            BASE
            if not filters.document_id
            else "FROM documents d LEFT JOIN legal_tasks t ON t.document_id=d.id WHERE d.result IS NOT NULL"
        )
        order = {
            "priority": "CASE COALESCE(t.priority,'normal') WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END, t.due_at IS NULL, julianday(t.due_at), d.created_at DESC,d.id",
            "due": "t.due_at IS NULL, julianday(t.due_at),d.created_at DESC,d.id",
            "newest": "d.created_at DESC,d.id",
        }[filters.sort]
        task_columns = ",".join(
            "t." + name
            for name in (
                "assignee",
                "status",
                "comment",
                "resolution",
                "due_at",
                "due_note",
                "deadline_calculation",
                "revision",
                "created_at",
                "updated_at",
                "title",
                "kind",
                "priority",
                "tags",
                "checklist",
                "reason",
            )
        )
        facts = ",".join(
            f"json_extract(d.result,'$.fields.\"{key}\"') AS fact_{index}"
            for index, key in enumerate(FACT_KEYS)
        )
        select = (
            "SELECT d.id AS document_id,d.filename,d.status AS document_status,d.reviewed,d.created_at AS document_created_at,d.summary_json,json_extract(d.result,'$.issues') AS issues_json,t.id AS task_id,"
            + task_columns
            + ","
            + facts
        )
        with self.work.store.connect() as db:
            # Counts, rows and export share one snapshot during concurrent edits.
            db.execute("BEGIN")
            db.create_function("CASEFOLD", 1, str.casefold, deterministic=True)
            total = db.execute("SELECT COUNT(*) " + base + suffix, args).fetchone()[0]
            if export and total > 5000:
                raise HTTPException(422, "В выгрузке больше 5000 строк. Уточните фильтры.")
            page = min(filters.page, max(1, (total + filters.page_size - 1) // filters.page_size))
            limit, offset = (5000, 0) if export else (filters.page_size, (page - 1) * filters.page_size)
            rows = db.execute(
                select + " " + base + suffix + " ORDER BY " + order + " LIMIT ? OFFSET ?",
                [*args, limit, offset],
            ).fetchall()
            counts = dict(
                db.execute(
                    """SELECT COUNT(*) AS total,
                SUM(t.id IS NULL) AS unassigned,
                SUM(t.id IS NOT NULL AND t.status!='completed') AS active,
                SUM(t.status='waiting') AS waiting,
                SUM(t.status='completed') AS completed,
                SUM(t.status!='completed' AND julianday(t.due_at)<julianday('now')) AS overdue
                """
                    + BASE
                ).fetchone()
            )
        items = []
        for raw in rows:
            row = dict(raw)
            summary = json.loads(row["summary_json"]) if row["summary_json"] else {}
            task = None
            if row["task_id"]:
                task = {
                    name: row[name]
                    for name in (
                        "assignee",
                        "status",
                        "comment",
                        "resolution",
                        "due_at",
                        "due_note",
                        "revision",
                        "created_at",
                        "updated_at",
                        "title",
                        "kind",
                        "priority",
                        "reason",
                    )
                }
                task |= {
                    "id": row["task_id"],
                    "document_id": row["document_id"],
                    "tags": json.loads(row["tags"]),
                    "checklist": json.loads(row["checklist"]),
                    "deadline_calculation": json.loads(row["deadline_calculation"]),
                }
            items.append(
                {
                    "document": {
                        "id": row["document_id"],
                        "filename": row["filename"],
                        "status": row["document_status"],
                        "reviewed": bool(row["reviewed"]),
                        "created_at": row["document_created_at"],
                        **summary,
                        "issues": json.loads(row["issues_json"] or "[]"),
                        "facts": {
                            key: json.loads(row[f"fact_{i}"])
                            for i, key in enumerate(FACT_KEYS)
                            if row[f"fact_{i}"] is not None
                        },
                    },
                    "task": task,
                }
            )
        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": filters.page_size,
            "summary": {k: v or 0 for k, v in counts.items()},
        }

    def csv(self, filters):
        data = self.fetch(filters, export=True)
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, delimiter=";")
        writer.writerow(
            [
                "Документ",
                "Номер дела",
                "Должник",
                "Поручение",
                "Вид",
                "Приоритет",
                "Статус",
                "Ответственный",
                "Срок (ISO, часовой пояс)",
                "Основание срока",
                "Проверено пунктов",
                "Всего пунктов",
                "Метки",
                "Рабочие заметки",
                "Результат",
                "Дата получения / исходного события",
                "Правило расчёта",
                "Последний день (местное время)",
                "Часовой пояс суда / органа",
                "Подтверждение получения",
                "Версия расчёта",
            ]
        )
        for item in data["items"]:
            doc, task = item["document"], item["task"] or {}
            fields = doc["facts"]
            case = next(
                (
                    fields[k]["value"]
                    for k in ("дело_номер", "IdDeloNo")
                    if fields.get(k, {}).get("value") is not None
                ),
                "",
            )
            debtor = next(
                (
                    fields[k]["value"]
                    for k in ("фио", "DbtrName")
                    if fields.get(k, {}).get("value") is not None
                ),
                "",
            )
            checklist = task.get("checklist", [])
            calculation = task.get("deadline_calculation") or {}
            anchor = calculation.get("input", {})
            writer.writerow(
                [
                    safe_cell(value)
                    for value in [
                        doc["filename"],
                        case,
                        debtor,
                        task.get("title", ""),
                        KINDS.get(task.get("kind"), ""),
                        PRIORITIES.get(task.get("priority"), ""),
                        STATUSES.get(task.get("status"), "Без поручения"),
                        task.get("assignee", ""),
                        task.get("due_at", ""),
                        task.get("due_note", ""),
                        sum(bool(c["done"]) for c in checklist),
                        len(checklist),
                        ", ".join(task.get("tags", [])),
                        task.get("comment", ""),
                        task.get("resolution", ""),
                        anchor.get("received_on", ""),
                        calculation.get("rule", {}).get("basis", ""),
                        calculation.get("due_date", ""),
                        anchor.get("timezone", ""),
                        anchor.get("receipt_note", ""),
                        calculation.get("version", ""),
                    ]
                ]
            )
        return ("\ufeff" + buffer.getvalue()).encode("utf-8")


def workspace_router(work):
    router = APIRouter()
    service = LegalWorkspace(work)

    @router.get("/api/legal-workspace")
    def queue(filters: Annotated[QueueFilters, Query()]):
        return service.fetch(filters)

    @router.get("/api/legal-workspace/options")
    def options(request: Request):
        return {
            "actor": request.state.actor,
            "role": request.state.role,
            "assignees": sorted(work.assignees) if work.assignees is not None else None,
            "priorities": PRIORITIES,
            "kinds": KINDS,
            "statuses": STATUSES,
            "checklists": PRESETS,
        }

    @router.get("/api/legal-workspace/export")
    def export(filters: Annotated[QueueFilters, Query()]):
        return Response(
            service.csv(filters),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="legal-workspace.csv"'},
        )

    return router
