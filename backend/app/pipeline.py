import logging
import multiprocessing
import threading
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

from app.config import Settings
from app.domain import ExtractionResult
from app.mail import MailService
from app.store import Store
from app.workflow import DocumentWorkflow

log = logging.getLogger(__name__)


def process_file(path: Path, filename: str, config: Settings) -> ExtractionResult:
    return DocumentWorkflow(config).run(path, filename)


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
                if self.mail.queue.thread is None:
                    self.mail.send([row["id"]])
                else:
                    self.mail.queue.enqueue(row["id"])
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
