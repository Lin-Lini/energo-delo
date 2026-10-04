import logging
import multiprocessing
import threading
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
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
        self.executor = None

    def start(self):
        self.store.recover()
        self.executor = ProcessPoolExecutor(
            max_workers=self.config.worker_processes, mp_context=multiprocessing.get_context("spawn")
        )
        self.thread = threading.Thread(target=self.run, daemon=True, name="document-worker")
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.wake_event.set()
        if self.thread:
            self.thread.join(timeout=5)
        if self.executor:
            self.executor.shutdown(wait=False, cancel_futures=True)

    def run(self):
        if self.executor is None:
            # Direct invocation is useful for deterministic tests without subprocesses.
            self.run_inline()
            return
        active = {}
        broken = False
        while not self.stop_event.is_set():
            while len(active) < self.config.worker_processes and not self.stop_event.is_set() and not broken:
                row = self.store.claim()
                if row is None:
                    break
                try:
                    future = self.executor.submit(
                        process_file, Path(row["path"]), row["filename"], self.config
                    )
                    active[future] = row
                except RuntimeError:
                    self.store.fail(row["id"], "Процесс обработки недоступен; повторите документ.")
                    broken = True
                    break
            if broken and not active:
                self.executor.shutdown(wait=False, cancel_futures=True)
                self.executor = ProcessPoolExecutor(
                    max_workers=self.config.worker_processes, mp_context=multiprocessing.get_context("spawn")
                )
                broken = False
            if not active:
                self.wake_event.wait(1)
                self.wake_event.clear()
                continue
            done, _ = wait(active, timeout=0.5, return_when=FIRST_COMPLETED)
            for future in done:
                row = active.pop(future)
                try:
                    result = future.result()
                    self.store.finish(row["id"], result)
                except Exception as exc:
                    broken = broken or isinstance(exc, BrokenProcessPool)
                    self.record_failure(row, exc)
                else:
                    self.dispatch_mail(row, result)

    def record_failure(self, row, error):
        log.warning("Document %s failed: %s", row["id"], type(error).__name__)
        message = (
            str(error)[:300]
            if isinstance(error, (ValueError, RuntimeError))
            else (f"Ошибка обработки ({type(error).__name__}). Проверьте формат и целостность файла.")
        )
        self.store.fail(row["id"], message)

    def dispatch_mail(self, row, result):
        if result.needs_lawyer and self.config.auto_mail:
            try:
                self.mail.send([row["id"]])
            except Exception as exc:
                log.warning("Mail dispatch failed for %s: %s", row["id"], type(exc).__name__)

    def run_inline(self):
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
                self.record_failure(row, exc)
            else:
                self.dispatch_mail(row, result)
