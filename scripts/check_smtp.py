"""Validate the configured SMTP connection; optionally send a harmless test message."""

import argparse
import json
import smtplib
import sys
import uuid
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import Settings  # noqa: E402
from app.mail import MailConfigurationError, check_smtp, smtp_connection  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Проверка SMTP без отправки судебных документов")
    parser.add_argument("--send-test", action="store_true", help="Отправить тестовое письмо без документов")
    parser.add_argument("--config", type=Path, help="Путь к app.local.toml или другому конфигу приложения")
    args = parser.parse_args()
    try:
        config = Settings.from_model_config(app_path=args.config)
    except ValueError:
        print(
            json.dumps(
                {"ok": False, "error": "Проверьте TOML-конфигурацию приложения и моделей."},
                ensure_ascii=False,
            )
        )
        return 1
    result = check_smtp(config)
    if args.send_test and result["ok"]:
        message = EmailMessage(policy=SMTP)
        message["From"] = config.mail_from
        message["To"] = config.mail_to
        message["Date"] = formatdate(localtime=False)
        message["Message-ID"] = f"<{uuid.uuid4().hex}@{config.mail_from.rsplit('@', 1)[1]}>"
        message["Subject"] = "ЭнергоДело: проверка почты"
        message.set_content(
            "Тестовое письмо для проверки доставки. Судебных документов и персональных данных нет."
        )
        transmitting = False
        accepted = False
        try:
            with smtp_connection(config) as client:
                transmitting = True
                client.send_message(message)
                accepted = True
        except (MailConfigurationError, OSError, smtplib.SMTPException):
            if not accepted:
                result = {
                    "ok": False,
                    "message_sent": None if transmitting else False,
                    "error": "Отправка не подтверждена. Проверьте SMTP и ящик получателя перед повтором.",
                }
        if accepted:
            result.update(message_sent=True, recipient=config.mail_to, accepted_by_smtp=True)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
