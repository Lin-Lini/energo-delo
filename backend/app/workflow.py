"""Explicit document workflow. Models cannot choose or skip mandatory stages."""

import hashlib
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from app.config import Settings
from app.domain import ExtractionResult, PageText
from app.extraction.court import extract_court, primary_text
from app.extraction.fssp import extract_fssp, extract_fssp_pdf
from app.extraction.triage import find_markers
from app.model import ModelAdapter
from app.ocr_refinement import refine_court
from app.pdf_reader import read_pdf
from app.validation import validate_result

WORKFLOW_VERSION = "documents/2.1"


@dataclass(frozen=True)
class AgentDefinition:
    id: str
    title: str
    kind: str
    capabilities: tuple[str, ...]


AGENTS = (
    AgentDefinition("reader", "Чтение и OCR", "tool", ("read_pdf", "read_xml", "ocr")),
    AgentDefinition("extractor", "Извлечение реквизитов", "rules+model", ("extract_fields",)),
    AgentDefinition("legal", "Маршрут юристу", "rules", ("match_legal_markers",)),
    AgentDefinition(
        "verifier", "Проверка источников и сумм", "policy", ("validate_evidence", "check_amounts")
    ),
    AgentDefinition("privacy", "Маскирование чувствительных данных", "service", ("pseudonymize",)),
    AgentDefinition("copilot", "Помощник сотрудника", "model+tools", ("explain", "search_guidance")),
)


class Trace:
    def __init__(self):
        self.events = []

    @contextmanager
    def stage(self, name: str, kind: str):
        started = time.perf_counter()
        event = {"node": name, "kind": kind, "version": WORKFLOW_VERSION, "status": "completed"}
        try:
            yield event
        except Exception:
            event["status"] = "failed"
            raise
        finally:
            event["duration_ms"] = round((time.perf_counter() - started) * 1000, 2)
            self.events.append(event)


class DocumentWorkflow:
    def __init__(self, config: Settings, *, pdf_reader=None):
        self.config = config
        self.pdf_reader = pdf_reader or read_pdf

    def run(self, path: Path, filename: str) -> ExtractionResult:
        trace = Trace()
        with trace.stage("reader", "tool") as event:
            raw = path.read_bytes()
            event["source_sha256"] = hashlib.sha256(raw).hexdigest()
            if path.suffix.lower() == ".pdf":
                pages = self.pdf_reader(path, self.config.cache_dir)
            elif path.suffix.lower() == ".xml":
                pages = []
            else:
                raise ValueError("Поддерживаются только PDF и XML")
        with trace.stage("extractor.rules", "rules"):
            if path.suffix.lower() == ".xml":
                result = extract_fssp(raw, filename)
            else:
                first = (pages[0].text[:1800] if pages else "").casefold()
                is_fssp = any(
                    s in first for s in ("o_ip_", "судебный пристав-исполнитель", "судебных приставов")
                )
                result = extract_fssp_pdf(pages, filename) if is_fssp else extract_court(pages, filename)
                result.pages = pages
        with trace.stage("reader.refine", "tool") as event:
            if path.suffix.lower() == ".pdf":
                before = {key: field.model_dump() for key, field in result.fields.items()}
                result = refine_court(path, result, self.config.cache_dir)
                event["recovered_fields"] = [
                    key for key, field in result.fields.items() if field.model_dump() != before.get(key)
                ]
        with trace.stage("legal", "rules"):
            if path.suffix.lower() == ".pdf":
                primary = [
                    PageText(
                        number=p.number,
                        text=primary_text(p.text),
                        method=p.method,
                        confidence=p.confidence,
                    )
                    for p in pages
                ]
                result.markers = find_markers(primary)
                result.needs_lawyer = bool(result.markers)
                if result.needs_lawyer and result.document_type == "unknown":
                    result.document_type, result.table = "legal_act", "legal"
            if result.table in ("legal", "unknown"):
                result.fields = {}
        with trace.stage("extractor.model", "model") as event:
            result = ModelAdapter(self.config).enrich(result)
            if result.model_run:
                event.update(
                    {
                        k: result.model_run[k]
                        for k in ("status", "profile", "prompt_sha256")
                        if k in result.model_run
                    }
                )
            else:
                event["status"] = "skipped"
        with trace.stage("verifier", "policy"):
            result = validate_result(result)
        result.workflow_trace = trace.events
        return result
