"""Durable single-instance dispatch with bounded retries and safe recovery."""

import json
import logging
import threading
import time

from app.store import now

log = logging.getLogger(__name__)


class MailQueue:
    def __init__(self, store, mail, config):
        self.store, self.mail, self.config = store, mail, config
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()
        self.thread = None
        with store.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS mail_jobs (
                    document_id TEXT PRIMARY KEY, status TEXT NOT NULL,
                    attempts INTEGER NOT NULL, next_attempt_at REAL NOT NULL,
                    recipient TEXT NOT NULL, mode TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS mail_attempts (
                    id INTEGER PRIMARY KEY, document_id TEXT NOT NULL, created_at TEXT NOT NULL,
                    status TEXT NOT NULL, retryable INTEGER NOT NULL, error TEXT
                );
            """)

    def enqueue(self, document_id):
        with self.store.connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO mail_jobs VALUES(?,?,?,?,?,?,?)",
                (document_id, "queued", 0, time.time(), self.config.mail_to, self.config.mail_mode, now()),
            )
        self.wake_event.set()

    def start(self):
        with self.store.connect() as db:
            db.execute(
                "UPDATE outbox SET status='uncertain',error='Доставка прервана; проверьте ящик.' WHERE status='sending' AND document_id IN (SELECT document_id FROM mail_jobs WHERE status='running')"
            )
            db.execute("UPDATE mail_jobs SET status='blocked' WHERE status='running'")
        self.thread = threading.Thread(target=self.run, daemon=True, name="mail-dispatcher")
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.wake_event.set()
        if self.thread:
            self.thread.join(timeout=self.config.smtp_timeout + 1)

    def jobs(self):
        with self.store.connect() as db:
            return [
                dict(row) for row in db.execute("SELECT * FROM mail_jobs ORDER BY updated_at DESC LIMIT 200")
            ]

    def run_due(self):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM mail_jobs WHERE status IN ('queued','retry') AND next_attempt_at<=? ORDER BY next_attempt_at LIMIT 1",
                (time.time(),),
            ).fetchone()
            if not row:
                return False
            job = dict(row)
            db.execute(
                "UPDATE mail_jobs SET status='running',updated_at=? WHERE document_id=?",
                (now(), job["document_id"]),
            )
        if job["recipient"] != self.config.mail_to or job["mode"] != self.config.mail_mode:
            status = "blocked"
            attempts = job["attempts"]
            next_at = job["next_attempt_at"]
        else:
            self.mail.send([job["document_id"]])
            with self.store.connect() as db:
                outbox = db.execute(
                    "SELECT status FROM outbox WHERE document_id=?", (job["document_id"],)
                ).fetchone()
                attempt = db.execute(
                    "SELECT retryable FROM mail_attempts WHERE document_id=? ORDER BY id DESC LIMIT 1",
                    (job["document_id"],),
                ).fetchone()
            attempts = job["attempts"] + 1
            accepted = outbox and outbox["status"] in ("local", "sent")
            retry = (
                outbox
                and outbox["status"] == "failed"
                and attempt
                and attempt["retryable"]
                and attempts < self.config.mail_max_attempts
            )
            status = "completed" if accepted else "retry" if retry else "blocked"
            next_at = time.time() + min(3600, self.config.mail_retry_delay_seconds * 2 ** (attempts - 1))
        with self.store.connect() as db:
            db.execute(
                "UPDATE mail_jobs SET status=?,attempts=?,next_attempt_at=?,updated_at=? WHERE document_id=?",
                (status, attempts, next_at, now(), job["document_id"]),
            )
        return True

    def run(self):
        while not self.stop_event.is_set():
            try:
                if self.run_due():
                    continue
            except Exception as error:
                log.warning("Mail queue interrupted: %s", type(error).__name__)
            self.wake_event.wait(1)
            self.wake_event.clear()

    def resolve(self, document_id, received, note, actor):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            job = db.execute("SELECT * FROM mail_jobs WHERE document_id=?", (document_id,)).fetchone()
            outbox = db.execute("SELECT * FROM outbox WHERE document_id=?", (document_id,)).fetchone()
            if (
                not job
                or not outbox
                or job["status"] == "running"
                or outbox["status"] not in ("uncertain", "failed")
            ):
                return False
            status = ("local" if job["mode"] == "local" else "sent") if received else "failed"
            db.execute("UPDATE outbox SET status=?,error=NULL WHERE document_id=?", (status, document_id))
            db.execute(
                "UPDATE mail_jobs SET status=?,attempts=0,next_attempt_at=?,updated_at=? WHERE document_id=?",
                ("completed" if received else "queued", time.time(), now(), document_id),
            )
            db.execute(
                "INSERT INTO audit(document_id,created_at,action,payload) VALUES(?,?,?,?)",
                (
                    document_id,
                    now(),
                    "mail_resolution",
                    json.dumps({"actor": actor, "received": received, "note": note}),
                ),
            )
        self.wake_event.set()
        return True
