"""Run inside the application container; never prints data, token or replacement map."""

import argparse
import json
from pathlib import Path

import httpx
from app.config import settings
from app.privacy_client import protect

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", type=Path, default=Path("/app/artifacts/tmp/privacy-service-check.json"))
args = parser.parse_args()

texts = [
    "ИВАНОВ ИВАН ИВАНОВИЧ. ИНН = 012345678901. Дата рождения 01.02.1990.",
    "Паспорт 45 12 123456. СНИЛС 123-456-789 01. Телефон +7 (999) 123-45-67.",
    "Email user@example.invalid. Счёт 40817810000000000001. Адрес: г. Учебный, ул. Примерная, д. 12;",
    "Основной долг 1 250,50 руб. Сумма в реестре: 1250.50.",
]
masked = protect(texts, settings, ["1250.50"])
assert masked.boundary == "service"
assert [masked.restore(t) for t in masked.texts] == texts
for marker in [
    "012345678901",
    "ИВАНОВ",
    "01.02.1990",
    "123456",
    "123-456-789",
    "123-45-67",
    "user@example",
    "40817810000000000001",
    "Примерная",
    "1 250,50",
    "1250.50",
]:
    assert marker not in "\n".join(masked.texts)
with httpx.Client(timeout=5, trust_env=False) as client:
    unauthorized = client.post(settings.privacy_url + "/v1/mask", json={"texts": ["test"]})
    assert unauthorized.status_code == 401
report = {
    "boundary": masked.boundary,
    "version": masked.version,
    "synthetic_fragments": len(texts),
    "replacements": len(masked.mapping),
    "roundtrip_exact": True,
    "selected_sensitive_patterns_hidden": True,
    "unauthorized_rejected": True,
    "pii_recall_measured": False,
}
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report, indent=2))
