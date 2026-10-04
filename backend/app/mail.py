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


class OriginalUnavailable(ValueError):
    pass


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
                recipient = self.config.mail_to
                if not re.fullmatch(r"[^\s@<>,;]+@[^\s@<>,;]+\.[^\s@<>,;]+", recipient):
                    summary["errors"].append("В настройках указан некорректный email юриста.")
                    continue
                safe_name = re.sub(r"[\x00-\x1f\x7f]", " ", Path(row["filename"]).name)
                subject = f"Требуется проверка юриста: {safe_name}"
                delivery = self.reserve(row, recipient, subject)
                if delivery is None:
                    summary["skipped"] += 1
                    continue
                mail_id, path = delivery
                try:
                    message = self.prepare(row, result, mail_id, recipient, subject, safe_name)
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(message.as_bytes())
                except OriginalUnavailable as exc:
                    status, error = "failed", str(exc)
                except (OSError, ValueError):
                    status, error = (
                        "failed",
                        "Не удалось подготовить письмо. Проверьте файл и настройки почты.",
                    )
                else:
                    status, error = self.deliver(message)
                with self.store.connect() as db:
                    db.execute("UPDATE outbox SET status=?,error=? WHERE id=?", (status, error, mail_id))
                if status in ("local", "sent"):
                    summary["sent"] += 1
                else:
                    summary["errors"].append(error)
        return summary

    def reserve(self, row: dict, recipient: str, subject: str) -> tuple[str, Path] | None:
        # Reserve in SQLite, so separate service instances cannot deliver the same act.
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM outbox WHERE document_id=?", (row["id"],)).fetchone()
            if existing and existing["status"] != "failed":
                return None
            mail_id = existing["id"] if existing else uuid.uuid4().hex
            path = self.store.directory / "outbox" / f"{mail_id}.eml"
            db.execute(
                "INSERT INTO outbox VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(document_id) DO UPDATE SET "
                "status='sending',recipient=excluded.recipient,subject=excluded.subject,"
                "path=excluded.path,error=NULL",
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
        return mail_id, path

    def prepare(self, row, result, mail_id, recipient, subject, safe_name):
        source = Path(row["path"])
        try:
            attachment = source.read_bytes()
        except OSError:
            raise OriginalUnavailable(
                "Оригинал документа недоступен. Восстановите файл перед отправкой."
            ) from None
        if hashlib.sha256(attachment).hexdigest() != row["sha256"]:
            raise OriginalUnavailable(
                "Оригинал документа изменён. Восстановите исходный файл перед отправкой."
            )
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
            f"Добрый день!\n\nДокумент {row['filename']} направлен на дополнительную проверку.\n\n"
            f"Основания отбора:\n{reasons}\n\nОригинал во вложении.\nSHA-256: {row['sha256']}\n\n"
            "ЭнергоДело. Автоматический отбор требует юридической проверки."
        )
        message.add_attachment(
            attachment,
            maintype="application",
            subtype="pdf" if source.suffix.lower() == ".pdf" else "xml",
            filename=safe_name,
        )
        return message

    def deliver(self, message) -> tuple[str, str | None]:
        delivered = "local" if self.config.mail_mode == "local" else "sent"
        transmitting, accepted = False, False
        try:
            host = "127.0.0.1" if self.config.mail_mode == "local" else self.config.smtp_host
            with smtplib.SMTP(host, self.config.smtp_port, timeout=15) as client:
                if self.config.smtp_starttls and self.config.mail_mode != "local":
                    client.starttls(context=ssl.create_default_context())
                if self.config.smtp_user and self.config.mail_mode != "local":
                    client.login(self.config.smtp_user, self.config.smtp_password)
                transmitting = True
                client.send_message(message)
                accepted = True
        except (
            smtplib.SMTPRecipientsRefused,
            smtplib.SMTPSenderRefused,
            smtplib.SMTPAuthenticationError,
            smtplib.SMTPDataError,
            smtplib.SMTPNotSupportedError,
        ):
            if accepted:
                return delivered, None
            return "failed", "SMTP отклонил письмо или настройки. Проверьте параметры и повторите."
        except (OSError, smtplib.SMTPException):
            if accepted:
                # A lost QUIT reply does not undo the server's successful DATA acknowledgement.
                return delivered, None
            if transmitting:
                return (
                    "uncertain",
                    "Соединение SMTP прервано. Доставка не подтверждена; проверьте ящик перед повторной отправкой.",
                )
            return "failed", "SMTP недоступен. Проверьте подключение и повторите отправку."
        return delivered, None
