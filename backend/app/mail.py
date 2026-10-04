"""Transactional outbox, authenticated TLS delivery and a local SMTP mailbox."""

import hashlib
import json
import re
import smtplib
import ssl
import threading
import uuid
from contextlib import contextmanager
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate
from pathlib import Path

from aiosmtpd.controller import Controller

from app.config import Settings
from app.mail_queue import MailQueue
from app.store import Store, now


class OriginalUnavailable(ValueError):
    pass


class MailConfigurationError(ValueError):
    pass


def valid_email(address: str) -> bool:
    return bool(re.fullmatch(r"[^\s@<>,;]+@[^\s@<>,;]+\.[^\s@<>,;]+", address))


def smtp_password(config: Settings) -> str:
    if config.smtp_password_file is None:
        return config.smtp_password
    if config.smtp_password:
        raise MailConfigurationError("Указаны два источника пароля SMTP. Используйте отдельный файл.")
    try:
        with config.smtp_password_file.open("r", encoding="utf-8") as source:
            raw = source.read(4097)
    except (OSError, UnicodeError):
        raise MailConfigurationError("Файл пароля SMTP недоступен или имеет неверную кодировку.") from None
    password = raw.rstrip("\r\n")
    if not password or len(raw) > 4096:
        raise MailConfigurationError("Файл пароля SMTP пуст или превышает допустимый размер.")
    return password


def validate_mail_config(config: Settings) -> str:
    if not valid_email(config.mail_to) or not valid_email(config.mail_from):
        raise MailConfigurationError("Укажите корректные email отправителя и ответственного сотрудника.")
    if config.mail_mode == "local":
        return ""
    if config.smtp_tls == config.smtp_starttls:
        raise MailConfigurationError("Для внешнего SMTP включите ровно один режим: TLS или STARTTLS.")
    if not config.smtp_host or any(
        char.isspace() or ord(char) < 32 or ord(char) == 127 for char in config.smtp_host
    ):
        raise MailConfigurationError("Укажите имя SMTP-сервера без пробелов и схемы URL.")
    if "://" in config.smtp_host or "/" in config.smtp_host:
        raise MailConfigurationError("Укажите имя SMTP-сервера без схемы URL и пути.")
    if config.mail_to.lower().endswith(".local") or config.mail_from.lower().endswith(".local"):
        raise MailConfigurationError("Для внешнего SMTP замените демонстрационные email на реальные.")
    password = smtp_password(config)
    if bool(config.smtp_user) != bool(password):
        raise MailConfigurationError("Логин и пароль SMTP должны быть заданы вместе.")
    return password


@contextmanager
def smtp_connection(config: Settings):
    password = validate_mail_config(config)
    local = config.mail_mode == "local"
    host = "127.0.0.1" if local else config.smtp_host
    options = {"timeout": config.smtp_timeout}
    connector = smtplib.SMTP
    if config.smtp_tls and not local:
        connector = smtplib.SMTP_SSL
        options["context"] = ssl.create_default_context()
    with connector(host, config.smtp_port, **options) as client:
        if config.smtp_starttls and not local:
            client.starttls(context=ssl.create_default_context())
        if config.smtp_user and not local:
            client.login(config.smtp_user, password)
        yield client


def check_smtp(config: Settings) -> dict:
    """Check TLS and authentication without submitting a message or touching the outbox."""
    try:
        with smtp_connection(config) as client:
            code, _ = client.noop()
            if code != 250:
                raise smtplib.SMTPResponseException(code, b"SMTP check rejected")
    except MailConfigurationError as exc:
        return {"ok": False, "error": str(exc)}
    except smtplib.SMTPAuthenticationError:
        return {"ok": False, "error": "SMTP отклонил авторизацию. Проверьте логин и пароль приложения."}
    except (ssl.SSLError, smtplib.SMTPNotSupportedError):
        return {"ok": False, "error": "Не удалось установить защищённое SMTP-соединение."}
    except (OSError, smtplib.SMTPException):
        return {"ok": False, "error": "SMTP недоступен или отклонил проверку соединения."}
    return {
        "ok": True,
        "mode": config.mail_mode,
        "transport": "local" if config.mail_mode == "local" else "tls" if config.smtp_tls else "starttls",
        "authenticated": bool(config.smtp_user) and config.mail_mode == "smtp",
        "message_sent": False,
    }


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
        self.retryable = False
        self.queue = MailQueue(store, self, config)

    def start(self):
        if self.config.mail_mode == "local":
            self.controller = Controller(
                LocalMailbox(self.store.directory / "mailbox"),
                hostname="127.0.0.1",
                port=self.config.smtp_port,
            )
            self.controller.start()

    def start_dispatcher(self):
        self.queue.start()

    def stop(self):
        self.queue.stop()
        if self.controller:
            self.controller.stop()

    def send(self, document_ids: list[str] | None = None, include_demo: bool = False):
        summary = {"sent": 0, "skipped": 0, "errors": []}
        if include_demo and (self.config.mail_mode != "smtp" or not document_ids):
            summary["errors"].append("Для внешней отправки демонстрационных писем явно выберите документы.")
            return summary
        try:
            validate_mail_config(self.config)
        except MailConfigurationError as exc:
            summary["errors"].append(str(exc))
            return summary
        with self.lock:
            for row in self.store.completed():
                if document_ids is not None and row["id"] not in document_ids:
                    continue
                result = json.loads(row["result"])
                if not result["needs_lawyer"]:
                    continue
                recipient = self.config.mail_to
                safe_name = re.sub(r"[\x00-\x1f\x7f]", " ", Path(row["filename"]).name)
                subject = f"Требуется проверка юриста: {safe_name}"
                delivery = self.reserve(row, recipient, subject, include_demo)
                if delivery is None:
                    summary["skipped"] += 1
                    continue
                mail_id, path = delivery
                self.retryable = False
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
                    db.execute(
                        "INSERT INTO mail_attempts(document_id,created_at,status,retryable,error) VALUES(?,?,?,?,?)",
                        (row["id"], now(), status, int(self.retryable), error),
                    )
                if status in ("local", "sent"):
                    summary["sent"] += 1
                else:
                    summary["errors"].append(error)
        return summary

    def reserve(
        self,
        row: dict,
        recipient: str,
        subject: str,
        include_demo: bool = False,
    ) -> tuple[str, Path] | None:
        # Reserve in SQLite, so separate service instances cannot deliver the same act.
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM outbox WHERE document_id=?", (row["id"],)).fetchone()
            promote_demo = bool(existing and existing["status"] == "local" and include_demo)
            if existing and existing["status"] != "failed" and not promote_demo:
                return None
            mail_id = existing["id"] if existing and not promote_demo else uuid.uuid4().hex
            path = self.store.directory / "outbox" / f"{mail_id}.eml"
            if promote_demo:
                # Retain the local EML and its receipt; changing SMTP must not silently resend it.
                db.execute(
                    "INSERT INTO audit(document_id,created_at,action,payload) VALUES(?,?,?,?)",
                    (row["id"], now(), "mail_external_requested", json.dumps(dict(existing))),
                )
            db.execute(
                "INSERT INTO outbox VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(document_id) DO UPDATE SET "
                "id=excluded.id,created_at=excluded.created_at,status='sending',"
                "recipient=excluded.recipient,subject=excluded.subject,"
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
        message["Message-ID"] = f"<{mail_id}@{self.config.mail_from.rsplit('@', 1)[1]}>"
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
            with smtp_connection(self.config) as client:
                transmitting = True
                client.send_message(message)
                accepted = True
        except MailConfigurationError as exc:
            return "failed", str(exc)
        except (
            smtplib.SMTPRecipientsRefused,
            smtplib.SMTPSenderRefused,
            smtplib.SMTPAuthenticationError,
            smtplib.SMTPDataError,
            smtplib.SMTPNotSupportedError,
        ) as exc:
            code = getattr(exc, "smtp_code", 0)
            self.retryable = 400 <= code < 500 and not isinstance(exc, smtplib.SMTPAuthenticationError)
            if isinstance(exc, smtplib.SMTPRecipientsRefused):
                self.retryable = bool(exc.recipients) and all(
                    400 <= value[0] < 500 for value in exc.recipients.values()
                )
            if accepted:
                return delivered, None
            return "failed", "SMTP отклонил письмо или настройки. Проверьте параметры и повторите."
        except (OSError, smtplib.SMTPException) as exc:
            self.retryable = not transmitting and not isinstance(exc, ssl.SSLError)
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
