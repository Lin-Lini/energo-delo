"""Scoped, source-backed help. No model can edit a document or send mail here."""

import hashlib
import json
import re
import threading
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal

import anyio
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import ROOT, Settings
from app.integrations.config import CopilotConfig, load_copilot
from app.integrations.gateway import call_connector
from app.model_client import ModelClient, ModelError
from app.privacy import personal_hints
from app.privacy_client import PrivacyUnavailable, protect
from app.source_index import occurrences, retrieve, text_hash
from app.store import Store, now
from app.workflow import AGENTS, Trace


class CopilotError(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message


class CopilotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=3, max_length=1200)
    document_ids: list[str] = Field(min_length=1, max_length=3)
    use_model: bool = False

    @field_validator("document_ids")
    @classmethod
    def valid_ids(cls, values):
        if len(set(values)) != len(values) or any(not re.fullmatch(r"[a-f0-9]{32}", v) for v in values):
            raise ValueError("Select unique document IDs")
        return values

    @field_validator("question")
    @classmethod
    def no_credentials(cls, value):
        value = value.strip()
        if len(value) < 3 or re.search(r"\bsk-[A-Za-z0-9_-]{12,}|Bearer\s+\S+", value):
            raise ValueError("Do not put credentials in a document question")
        return value


class Source(BaseModel):
    id: str
    document_id: str | None = None
    filename: str
    page: int | None = None
    field: str | None = None
    kind: Literal["registry", "document", "guidance", "calculation"]
    text: str
    revision: int | None = None
    start: int | None = None
    end: int | None = None
    page_text_sha256: str | None = None


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str
    quote: str = Field(min_length=3, max_length=800)


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str = Field(min_length=1, max_length=2400)
    citations: list[Citation] = Field(min_length=1, max_length=8)


class NumericEvidenceError(ValueError):
    def __init__(self, pages: int, values: int):
        super().__init__("Unsupported numeric detail")
        self.diagnostics = {"unsupported_page_references": pages, "unsupported_numeric_values": values}


def build_context(rows: list[dict], max_chars: int, question: str = "") -> tuple[list[Source], bool]:
    sources, used, limited, seen = [], 0, False, set()

    def add(row, kind, text, page=None, field=None, start=None):
        nonlocal used, limited
        text = text[:800]
        page_data = next((p for p in row["result"]["pages"] if p["number"] == page), None)
        if kind == "document":
            if not page_data:
                return
            if start is None:
                matches = list(occurrences(page_data["text"], text))
                if not matches:
                    return  # A stitched marker summary is not a verbatim document source.
                left, right = matches[0]
                text = page_data["text"][left:right][:800]
                if len(matches) == 1:
                    start = left
            elif page_data["text"][start : start + len(text)] != text:
                return
        key = (row["id"], kind, page, field, text, start)
        if key in seen:
            return
        source = Source(
            id=f"S{len(sources) + 1:03d}",
            document_id=row["id"],
            filename=Path(row["filename"]).name,
            revision=row["revision"],
            page=page,
            field=field,
            kind=kind,
            text=text,
            start=start,
            end=start + len(text) if start is not None else None,
            page_text_sha256=text_hash(page_data["text"]) if page_data else None,
        )
        size = len(source.model_dump_json())
        if used + size > max_chars:
            limited = True
        else:
            sources.append(source)
            seen.add(key)
            used += size

    for row in rows:
        result = row["result"]
        add(
            row,
            "registry",
            f"Состояние реестра: {row['status']}; revision={row['revision']}; требует юриста={result['needs_lawyer']}.",
        )
    # Reserve evidence space before registry fields can exhaust the budget. Every page is searched.
    ranked = retrieve(rows, question)
    for row, page, start, end in ranked[:10]:
        add(row, "document", page["text"][start:end], page=page["number"], start=start)
    if len(ranked) > 10:
        limited = True
    for row in rows:
        result = row["result"]
        for issue in result["issues"]:
            add(row, "registry", issue["message"], field=issue.get("field"))
        for marker in result["markers"]:
            add(row, "document", marker["quote"], page=marker["page"])
        fields = sorted(result["fields"].items(), key=lambda pair: pair[1]["status"] != "uncertain")
        for key, value in fields:
            if value["value"] is None:
                continue
            if (
                any(term in question.casefold() for term in ("сумм", "долг", "взыск"))
                and key
                not in {
                    "дз_осн",
                    "дз_пени",
                    "дз_пошлина",
                    "IdDebtSum",
                    "rub_deb",
                    "rub_peni",
                    "rub_poshlina",
                    "rub_post",
                }
                and value["status"] != "uncertain"
            ):
                limited = True
                continue
            add(
                row,
                "registry",
                f"Запись реестра: {key} = {value['value']}; статус: {value['status']}.",
                field=key,
            )
            evidence = value.get("evidence") or {}
            quote = evidence.get("quote", "")
            page = next((p for p in result["pages"] if p["number"] == evidence.get("page")), None)
            if quote and page:
                add(row, "document", quote, page=page["number"], field=key)
    for row in rows:
        for page in row["result"]["pages"]:
            spans = sorted(
                (s.start, s.end)
                for s in sources
                if s.document_id == row["id"]
                and s.page == page["number"]
                and s.kind == "document"
                and s.start is not None
            )
            cursor = 0
            for start, end in spans:
                if page["text"][cursor:start].strip():
                    limited = True
                cursor = max(cursor, end)
            if page["text"][cursor:].strip():
                limited = True
    return sources, limited


def validate_draft(draft: Draft, sources: list[Source]) -> None:
    allowed = {s.id: s for s in sources}
    cited = {citation.source_id for citation in draft.citations}
    for citation in draft.citations:
        source = allowed.get(citation.source_id)
        if source is None or citation.quote not in source.text:
            raise ValueError("Citation is outside transmitted evidence")
    references = list(re.finditer(r"\b[SС]\d{3,}\b", draft.answer))
    if any("S" + reference.group()[1:] not in cited for reference in references):
        raise ValueError("Citation is outside transmitted evidence")
    # Catch invented numeric details as well as fabricated source references.
    pattern = r"(?<!\d)[+-]?\d[\d.,/-]*(?:[ \u00a0\u202f]\d{3}[\d.,/-]*)*(?!\d)"

    def canonical(number):
        raw = number.rstrip(".,").replace(" ", "").replace("\u00a0", "").replace("\u202f", "")
        # Identifier zeroes remain significant; dates and compound numbers stay strings.
        if len(raw) > 1 and raw.startswith("0") and raw[1].isdigit():
            return ("literal", raw)
        try:
            return ("number", Decimal(raw.replace(",", ".")))
        except InvalidOperation:
            return ("literal", raw)

    available = " ".join(s.text + " " + s.filename for s in sources)
    supported = {canonical(n) for n in re.findall(pattern, available)}
    cited_pages = {s.page for s in sources if s.id in cited and s.kind == "document" and s.page is not None}
    unsupported_pages, unsupported_values = 0, 0
    for number in re.finditer(pattern, draft.answer):
        if any(ref.start() <= number.start() and number.end() <= ref.end() for ref in references):
            continue
        prefix = draft.answer[max(0, number.start() - 30) : number.start()]
        is_page = re.search(r"\b(?:стр\.|страниц(?:а|е|у|ы|ах))\s*$", prefix, re.IGNORECASE)
        value = number.group().rstrip(".,")
        if is_page:
            suffix = draft.answer[number.end() :].lstrip().casefold()
            if (
                not value.isdecimal()
                or int(value) not in cited_pages
                or suffix.startswith(("руб", "коп", "₽"))
            ):
                unsupported_pages += 1
        elif canonical(number.group()) not in supported:
            unsupported_values += 1
    if unsupported_pages or unsupported_values:
        raise NumericEvidenceError(unsupported_pages, unsupported_values)
    if re.search(r"https?://|\bsk-[A-Za-z0-9_-]+|Bearer\s+\S+", draft.answer):
        raise ValueError("External links or credentials are not an answer")
    # Russian answers sometimes localize the source prefix. Resolve only validated citations.
    draft.answer = re.sub(r"\bС(\d{3,})\b", r"S\1", draft.answer)


class CopilotService:
    def __init__(self, store: Store, settings: Settings, config: CopilotConfig | None = None):
        self.store, self.settings, self.config = store, settings, config or load_copilot()
        self.slots = threading.BoundedSemaphore(self.config.max_concurrent_requests)
        with store.connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS copilot_runs (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, payload TEXT NOT NULL)"
            )

    def capabilities(self):
        return {
            "enabled": self.config.enabled,
            "model_available": self.settings.model_provider != "local"
            and ModelClient(self.settings).configured,
            "max_documents": self.config.max_documents,
            "connectors": [
                {"name": name, "builtin": c.builtin, "enabled": c.enabled, "tools": c.allowed_tools}
                for name, c in self.config.connectors.items()
            ],
            "agents": [vars(a) for a in AGENTS],
        }

    def recent(self):
        with self.store.connect() as db:
            rows = db.execute("SELECT payload FROM copilot_runs ORDER BY created_at DESC LIMIT 10").fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def ask(self, request: CopilotRequest) -> dict:
        if not self.config.enabled:
            raise CopilotError(503, "Помощник отключён.")
        if len(request.document_ids) > self.config.max_documents:
            raise CopilotError(400, "Слишком много документов в контексте.")
        if not self.slots.acquire(blocking=False):
            raise CopilotError(429, "Помощник занят. Повторите запрос позже.")
        try:
            return self._ask(request)
        finally:
            self.slots.release()

    def _ask(self, request: CopilotRequest):
        trace = Trace()
        with trace.stage("copilot.context", "policy"):
            rows = [self.store.get(i) for i in request.document_ids]
            if any(row is None for row in rows):
                raise CopilotError(404, "Документ не найден.")
            if any(not row["result"] or row["status"] in {"queued", "processing", "error"} for row in rows):
                raise CopilotError(409, "Дождитесь обработки выбранных документов.")
            versions = {r["id"]: r["revision"] for r in rows}
            sources, limited = build_context(rows, self.config.max_context_chars - 4000, request.question)
        with trace.stage("copilot.tools", "mcp") as event:
            tool_results = anyio.run(self._tools, request, rows)
            event["calls"] = [t for _, t in tool_results]
            for data, call in tool_results:
                if not data:
                    continue
                if call["connector"] == "finance":
                    sources.append(
                        Source(
                            id=f"S{len(sources) + 1:03d}",
                            document_id=call["document_id"],
                            filename="Арифметическая сверка",
                            kind="calculation",
                            text=f"Расчёт по записи реестра: общая сумма {data['total']} руб.; сумма известных компонентов {data['known_components']} руб.; превышение общей суммы: {data['exceeds_total']}. Набор компонентов может быть неполным; это не подтверждение оригинала.",
                        )
                    )
                    continue
                for item in data.get("items", [])[:3]:
                    if set(item) == {"id", "title", "text"} and all(
                        isinstance(v, str) for v in item.values()
                    ):
                        sources.append(
                            Source(
                                id=f"S{len(sources) + 1:03d}",
                                filename=item["title"][:100],
                                kind="guidance",
                                text=item["text"][:800],
                            )
                        )
        actions = []
        notes = []
        for row in rows:
            result = row["result"]
            uncertain = [k for k, f in result["fields"].items() if f["status"] == "uncertain"]
            missing = [k for k, f in result["fields"].items() if f["value"] is None]
            if uncertain:
                notes.append(f"{Path(row['filename']).name}: проверьте спорные поля: {', '.join(uncertain)}.")
            elif result["needs_lawyer"]:
                notes.append(
                    f"{Path(row['filename']).name}: найдено основание для передачи юристу. Проверьте статус письма в почтовом ящике."
                )
            else:
                notes.append(f"{Path(row['filename']).name}: результат доступен; пропуски отмечены отдельно.")
            actions.append(
                {
                    "type": "open_document",
                    "document_id": row["id"],
                    "label": "Проверить спорные поля" if uncertain else "Открыть документ",
                }
            )
            if missing:
                notes.append("Не найдены: " + ", ".join(missing) + ".")
            if result["needs_lawyer"]:
                actions.append({"type": "open_mail", "document_id": row["id"], "label": "Проверить доставку"})
            if any(term in request.question.casefold() for term in ("сумм", "долг", "взыск")):
                money = {
                    "дз_осн": "Основной долг",
                    "rub_deb": "Основной долг",
                    "IdDebtSum": "Общая сумма",
                    "дз_пени": "Пени",
                    "rub_peni": "Пени",
                    "дз_пошлина": "Госпошлина",
                    "rub_poshlina": "Госпошлина",
                    "rub_post": "Почтовые расходы",
                }
                for key, label in money.items():
                    field = result["fields"].get(key)
                    if field and field["value"] is not None:
                        suffix = "; требуется сверка" if field["status"] == "uncertain" else ""
                        notes.append(
                            f"В реестре: {label} — {field['value']}{suffix}. Источник доступен ниже."
                        )
            if "юрист" in request.question.casefold():
                notes.extend("Маркер: " + m["phrase"] for m in result["markers"][:3])
        answer = "\n".join(notes)
        mode, model_run, citations = "local", None, []
        with trace.stage("copilot.draft", "model") as event:
            if request.use_model and self.settings.model_provider != "local":
                cfg = self.settings.model_copy(
                    update={
                        "model_timeout": self.config.timeout_seconds,
                        "model_max_tokens": self.config.max_output_tokens,
                        "model_retries": 0,
                        "model_reasoning_effort": "low",
                    }
                )
                template = json.loads((ROOT / "backend/app/prompts/copilot.v1.json").read_text())
                system = json.dumps(template, ensure_ascii=False)
                content = json.dumps(
                    {
                        "question": request.question,
                        "sources": [s.model_dump() for s in sources],
                        "document_revisions": versions,
                        "context_limited": limited,
                        "response_schema": Draft.model_json_schema(),
                    },
                    ensure_ascii=False,
                )
                model_run = {
                    "prompt_version": template["version"],
                    "prompt_sha256": hashlib.sha256(system.encode()).hexdigest(),
                    "context_sha256": hashlib.sha256(content.encode()).hexdigest(),
                    "profile": cfg.model_profile,
                }
                try:
                    hints = [v for row in rows for v in personal_hints(row["result"]["fields"])]
                    masked = protect(
                        [request.question, *[s.text for s in sources], *[s.filename for s in sources]],
                        cfg,
                        hints,
                    )
                    masked_sources = [
                        s.model_copy(
                            update={
                                "text": masked.texts[i + 1],
                                "filename": masked.texts[len(sources) + i + 1],
                            }
                        ).model_dump()
                        for i, s in enumerate(sources)
                    ]
                    protected_content = json.dumps(
                        {
                            "question": masked.texts[0],
                            "sources": masked_sources,
                            "document_revisions": versions,
                            "context_limited": limited,
                            "response_schema": Draft.model_json_schema(),
                        },
                        ensure_ascii=False,
                    )
                    model_run["context_sha256"] = hashlib.sha256(protected_content.encode()).hexdigest()
                    model_run["privacy"] = {
                        "version": masked.version,
                        "boundary": masked.boundary,
                        "redactions": len(masked.mapping),
                    }
                    raw, metadata = ModelClient(cfg).complete(
                        [
                            {"role": "system", "content": system},
                            {"role": "user", "content": protected_content},
                        ],
                        Draft.model_json_schema(),
                    )
                    model_run.update(metadata)
                    draft = Draft.model_validate_json(raw)
                    draft.answer = masked.restore(draft.answer)
                    for citation in draft.citations:
                        citation.quote = masked.restore(citation.quote)
                    validate_draft(draft, sources)
                    answer, citations, mode = draft.answer, [c.model_dump() for c in draft.citations], "model"
                    model_run["status"] = "completed"
                except (ModelError, ValueError, PrivacyUnavailable) as error:
                    mode = "fallback"
                    model_run["status"] = "failed"
                    model_run["error"] = (
                        str(error)
                        if isinstance(error, ModelError)
                        else "privacy_unavailable"
                        if isinstance(error, PrivacyUnavailable)
                        else {
                            "Citation is outside transmitted evidence": "unsupported_citation",
                            "Unsupported numeric detail": "unsupported_numeric_detail",
                            "External links or credentials are not an answer": "unsafe_answer",
                            "Unknown privacy token": "unknown_privacy_token",
                        }.get(str(error), "invalid_model_json")
                    )
                    if isinstance(error, NumericEvidenceError):
                        model_run["grounding"] = error.diagnostics
                event["status"] = model_run["status"]
            else:
                event["status"] = "skipped"
        with trace.stage("copilot.publish", "policy"):
            if any(self.store.get(i)["revision"] != rev for i, rev in versions.items()):
                raise CopilotError(409, "Документ изменился. Повторите вопрос для актуальной версии.")
            response = {
                "id": uuid.uuid4().hex,
                "question": request.question,
                "created_at": now(),
                "document_ids": request.document_ids,
                "revisions": versions,
                "mode": mode,
                "answer": answer,
                "citations": citations,
                "sources": [s.model_dump() for s in sources],
                "actions": actions,
                "context_limited": limited,
                "search_scope": {
                    "pages_searched": sum(len(r["result"]["pages"]) for r in rows),
                    "documents_searched": len(rows),
                    "method": "lexical-all-pages-v1",
                },
                "model_run": model_run,
            }
        response["trace"] = trace.events
        with self.store.connect() as db:
            db.execute(
                "INSERT INTO copilot_runs VALUES(?,?,?)",
                (response["id"], response["created_at"], json.dumps(response, ensure_ascii=False)),
            )
        return response

    async def _tools(self, request, rows):
        results = []
        for connector in self.config.connectors.values():
            if connector.builtin == "guidance":
                results.append(
                    await call_connector(connector, "search_guidance", {"query": request.question})
                )
            else:
                for row in rows:
                    fields = row["result"]["fields"]
                    total = fields.get("IdDebtSum", {}).get("value")
                    components = [
                        fields[k]["value"]
                        for k in ("rub_deb", "rub_peni", "rub_poshlina")
                        if k in fields and fields[k]["value"] is not None
                    ]
                    if total is not None and components:
                        data, call = await call_connector(
                            connector,
                            "check_amounts",
                            {"total": str(total), "components": [str(v) for v in components]},
                        )
                        call["document_id"] = row["id"]
                        results.append((data, call))
        return results
