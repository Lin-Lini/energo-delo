"""Reversible, deterministic PII masking. Mapping stays inside the data boundary."""

import re
from dataclasses import dataclass
from datetime import date

VERSION = "privacy/1.0"
PERSONAL_FIELDS = {
    "фио",
    "фамилия",
    "имя",
    "отчетство",
    "паспорт",
    "снилс",
    "инн",
    "дата рождения",
    "соответчики_фио",
    "DbtrName",
    "DbtrAdr",
    "street",
    "улица",
    "IdDebtSum",
    "rub_deb",
    "rub_peni",
    "rub_poshlina",
    "rub_post",
    "дз_осн",
    "дз_пени",
    "дз_пошлина",
}
PATTERNS = (
    ("PERSON", r"(?i)\b[а-яё]{2,}(?:-[а-яё]{2,})?\s+[а-яё]{2,}\s+[а-яё]*(?:ович|евич|овна|евна|инична)\b"),
    ("INITIALS", r"\b[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?\s+[А-ЯЁ]\.\s*[А-ЯЁ]\."),
    ("SNILS", r"\b\d{3}[- ]\d{3}[- ]\d{3}\s*\d{2}\b"),
    ("PASSPORT", r"\b\d{2}\s?\d{2}\s+\d{6}\b"),
    ("CONTACT", r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"),
    ("PHONE", r"(?<!\d)(?:\+7|8)\s*\(?\d{3}\)?[ -]*\d{3}[ -]*\d{2}[ -]*\d{2}(?!\d)"),
    ("TAX_ID", r"(?i)(?<=инн)[ :=№-]*\d{10,12}\b"),
    ("ACCOUNT", r"\b\d{20}\b"),
    ("SECRET", r"\bsk-[A-Za-z0-9_-]{12,}"),
    ("AMOUNT", r"(?<![\w\d])\d+(?:[ \u00a0]\d{3})*(?:[.,]\d{1,2})?\s*(?:руб(?:лей|ль|ля)?\.?|р\.|₽)(?!\w)"),
)


@dataclass
class MaskedContext:
    texts: list[str]
    mapping: dict[str, dict[str, str]]
    version: str = VERSION
    boundary: str = "inline"

    def restore(self, text: str) -> str:
        for token, item in self.mapping.items():
            text = text.replace(token, item["raw"])
        if re.search(r"\[\[PII_\w+\]\]", text):
            raise ValueError("Unknown privacy token")
        return text

    def restore_value(self, value):
        if isinstance(value, str) and value in self.mapping:
            item = self.mapping[value]
            return item.get("canonical", item["raw"])
        return self.restore(value) if isinstance(value, str) else value


def mask_texts(texts: list[str], hints: list[str] | None = None) -> MaskedContext:
    combined = "\n".join(texts)
    if "[[PII_" in combined:
        raise ValueError("Reserved privacy placeholder in source")
    found = set()
    for value in hints or []:
        if len(value.strip()) >= 2 or value.strip().isdigit():
            found.add(value.strip())
    for _, pattern in PATTERNS:
        found.update(match.group().strip(" :=№-") for match in re.finditer(pattern, combined))
    for match in re.finditer(
        r"(?i)(?:родил\w*|дата\s+рождения)\s*[:—-]?\s*(\d{2}[./-]\d{2}[./-]\d{4}|\d{4}-\d{2}-\d{2})", combined
    ):
        found.add(match.group(1))
    # Label-based addresses are deliberately conservative; OCR variants can remain.
    for match in re.finditer(r"(?i)(?:адрес(?:\s+должника)?|прожива\w*)\s*[:—-]\s*([^\n;]{8,180})", combined):
        found.add(match.group(1).strip())
    mapping = {}
    masked = list(texts)
    for raw in sorted(found, key=lambda s: (-len(s), s)):
        token = f"[[PII_{len(mapping) + 1:04d}]]"
        pattern = re.compile(r"(?<!\w)" + re.escape(raw) + r"(?!\w)")
        if not any(pattern.search(text) for text in masked):
            continue
        item = {"raw": raw}
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}|\d{2}[./-]\d{2}[./-]\d{4}", raw):
                raise ValueError("Not a date")
            parsed = (
                date.fromisoformat(raw)
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw)
                else date(*map(int, raw.replace("/", ".").replace("-", ".").split(".")[::-1]))
            )
            item["canonical"] = parsed.isoformat()
        except (ValueError, TypeError):
            pass
        amount = re.fullmatch(
            r"(\d+(?:[ \u00a0]\d{3})*(?:[.,]\d{1,2})?)\s*(?:руб(?:лей|ль|ля)?\.?|р\.|₽)", raw, re.I
        )
        if amount:
            item["canonical"] = amount.group(1).replace(" ", "").replace("\u00a0", "").replace(",", ".")
        mapping[token] = item
        masked = [pattern.sub(lambda _: token, text) for text in masked]
    return MaskedContext(masked, mapping)


def personal_hints(fields: dict) -> list[str]:
    hints = []
    for key, field in fields.items():
        value = field.get("value") if isinstance(field, dict) else field.value
        if key not in PERSONAL_FIELDS or value is None:
            continue
        hints.append(str(value))
        if key == "дата рождения":
            try:
                hints.append(date.fromisoformat(str(value)).strftime("%d.%m.%Y"))
            except ValueError:
                pass
    return hints
