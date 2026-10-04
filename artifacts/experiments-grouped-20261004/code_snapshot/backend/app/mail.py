"""Transactional outbox and a real local SMTP sink for an offline demonstration."""

import hashlib
import json
import re
import smtplib
import ssl
import threading
import uuid
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate
from pathlib import Path

from aiosmtpd.controller import Controller

from app.config import Settings
from app.store import Store, now


class LocalMailbox:
    def __init__(self, directory: Path):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)

    async def handle_DATA(self, server, session, envelope):
        digest = hashlib.sha256(envelope.content).hexdigest()
        (self.directory / f"{digest}.eml").write_bytes(envelope.content)
        return "250 Message stored in local demonstration mailbox"


class MailService:
    def __init__(self, store: Store, config: Settings):
        self.store = store
        self.config = config
        self.controller = None
        self.lock = threading.Lock()

    def start(self):
        if self.config.mail_mode == "local":
            self.controller = Controller(
                LocalMailbox(self.store.directory / "mailbox"),
                hostname="127.0.0.1",
                port=self.config.smtp_port,
            )
            self.controller.start()

    def stop(self):
        if self.controller:
            self.controller.stop()

    def send(self, document_ids: list[str] | None = None):
        summary = {"sent": 0, "skipped": 0, "errors": []}
        with self.lock:
            for row in self.store.completed():
                if document_ids is not None and row["id"] not in document_ids:
                    continue
                result = json.loads(row["result"])
                if not result["needs_lawyer"]:
                    continue
                with self.store.connect() as db:
                    existing = db.execute("SELECT * FROM outbox WHERE document_id=?", (row["id"],)).fetchone()
                # Unknown outcomes must not trigger duplicate real-world deliveries.
                if existing and existing["status"] in ("local", "sent", "sending", "uncertain"):
                    summary["skipped"] += 1
                    continue
                mail_id = existing["id"] if existing else uuid.uuid4().hex
                source = Path(row["path"])
                safe_name = re.sub(r"[\x00-\x1f\x7f]", " ", Path(row["filename"]).name)
                subject = f"Требуется проверка юриста: {safe_name}"
                recipient = self.config.mail_to
                if not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", recipient):
                    summary["errors"].append("В настройках указан некорректный email юриста.")
                    continue
                message = EmailMessage(policy=SMTP)
                message["From"] = self.config.mail_from
                message["To"] = recipient
                message["Subject"] = subject
                message["Date"] = formatdate(localtime=False)
                message["Message-ID"] = f"<{mail_id}@energo.local>"
                reasons = "\n\n".join(
                    f"• {m['phrase']}\n  Страница {m['page']}: {m['quote']}" for m in result["markers"]
                )
                message.set_content(
                    f"Добрый день!\n\nДокумент {row['filename']} направлен на дополнительную проверку.\n\nОснования отбора:\n{reasons}\n\nОригинал во вложении.\nSHA-256: {row['sha256']}\n\nЭнергоДело. Автоматический отбор требует юридической проверки."
                )
                message.add_attachment(
                    source.read_bytes(),
                    maintype="application",
                    subtype="pdf" if source.suffix.lower() == ".pdf" else "xml",
                    filename=safe_name,
                )
                directory = self.store.directory / "outbox"
                directory.mkdir(exist_ok=True)
                path = directory / f"{mail_id}.eml"
                path.write_bytes(message.as_bytes())
                with self.store.connect() as db:
                    db.execute(
                        "INSERT INTO outbox VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(document_id) DO UPDATE SET status='sending',error=NULL",
                        (
                            mail_id,
                            row["id"],
                            now(),
                            "sending",
                            recipient,
                            subject,
                            self.store.encode_path(path),
                            None,
                        ),
                    )
                # SMTP disconnects/timeouts after DATA are ambiguous. Conservatively mark uncertain.
                try:
                    host = "127.0.0.1" if self.config.mail_mode == "local" else self.config.smtp_host
                    with smtplib.SMTP(host, self.config.smtp_port, timeout=15) as client:
                        if self.config.smtp_starttls and self.config.mail_mode != "local":
                            client.starttls(context=ssl.create_default_context())
                        if self.config.smtp_user and self.config.mail_mode != "local":
                            client.login(self.config.smtp_user, self.config.smtp_password)
                        client.send_message(message)
                    status, error = ("local" if self.config.mail_mode == "local" else "sent"), None
                    summary["sent"] += 1
                except (
                    ConnectionRefusedError,
                    smtplib.SMTPRecipientsRefused,
                    smtplib.SMTPAuthenticationError,
                ):
                    status, error = (
                        "failed",
                        "SMTP отклонил подключение, адресата или авторизацию. Проверьте настройки и повторите.",
                    )
                    summary["errors"].append(error)
                except (OSError, smtplib.SMTPException):
                    status, error = (
                        "uncertain",
                        "Соединение SMTP прервано. Доставка не подтверждена; проверьте ящик перед повторной отправкой.",
                    )
                    summary["errors"].append(error)
                with self.store.connect() as db:
                    db.execute("UPDATE outbox SET status=?,error=? WHERE id=?", (status, error, mail_id))
        return summary
