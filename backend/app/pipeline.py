import logging
import threading
from pathlib import Path

from app.config import Settings
from app.domain import ExtractionResult, PageText
from app.extraction.court import extract_court
from app.extraction.fssp import extract_fssp, extract_fssp_pdf
from app.extraction.triage import find_markers
from app.mail import MailService
from app.model import ModelAdapter
from app.pdf_reader import read_pdf
from app.store import Store
from app.validation import validate_result

log = logging.getLogger(__name__)


def process_file(path: Path, filename: str, config: Settings) -> ExtractionResult:
    if path.suffix.lower() == ".xml":
        result = extract_fssp(path.read_bytes(), filename)
    elif path.suffix.lower() == ".pdf":
        pages = read_pdf(path, config.cache_dir)
        first = (pages[0].text[:1800] if pages else "").casefold()
        if "o_ip_" in first or "судебный пристав-исполнитель" in first or "судебных приставов" in first:
            result = extract_fssp_pdf(pages, filename)
        else:
            result = extract_court(pages, filename)
        result.pages = pages
        primary_pages = [
            PageText(
                number=p.number,
                text=p.text.split("[Повторное OCR верхней части страницы]")[0],
                method=p.method,
                confidence=p.confidence,
            )
            for p in pages
        ]
        result.markers = find_markers(primary_pages)
        result.needs_lawyer = bool(result.markers)
        if result.needs_lawyer and result.document_type == "unknown":
            result.document_type, result.table = "legal_act", "legal"
    else:
        raise ValueError("Поддерживаются только PDF и XML")
    if result.table in ("legal", "unknown"):
        # The debt table is not applicable to a general judicial act.
        result.fields = {}
    result = ModelAdapter(config).enrich(result)
    return validate_result(result)


class Worker:
    def __init__(self, store: Store, config: Settings, mail: MailService):
        self.store, self.config, self.mail = store, config, mail
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()
        self.thread = None

    def start(self):
        self.store.recover()
        self.thread = threading.Thread(target=self.run, daemon=True, name="document-worker")
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.wake_event.set()
        if self.thread:
            self.thread.join(timeout=5)

    def run(self):
        while not self.stop_event.is_set():
            row = self.store.claim()
            if row is None:
                self.wake_event.wait(1)
                self.wake_event.clear()
                continue
            try:
                result = process_file(Path(row["path"]), row["filename"], self.config)
                self.store.finish(row["id"], result)
            except Exception as exc:
                log.warning("Document %s failed: %s", row["id"], type(exc).__name__)
                if isinstance(exc, (ValueError, RuntimeError)):
                    message = str(exc)[:300]
                else:
                    message = (
                        f"Ошибка обработки ({type(exc).__name__}). Проверьте формат и целостность файла."
                    )
                self.store.fail(row["id"], message)

            else:
                if result.needs_lawyer and self.config.auto_mail:
                    try:
                        self.mail.send([row["id"]])
                    except Exception as exc:
                        log.warning("Mail dispatch failed for %s: %s", row["id"], type(exc).__name__)
