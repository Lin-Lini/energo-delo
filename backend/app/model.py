"""Optional, replaceable JSON extraction. Untrusted document text never becomes instructions."""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import Settings
from app.domain import Evidence, ExtractedField, ExtractionResult, Issue
from app.model_client import ModelClient, ModelError
from app.privacy import personal_hints
from app.privacy_client import PrivacyUnavailable, protect
from app.prompting import build_extraction_prompt
from app.review_policy import automatic_acceptance
from app.validation import validate_value

IDENTIFIER_FIELDS = {"инн", "снилс", "паспорт", "дело_номер", "IdDocNo", "IpNo", "IdDeloNo"}
FIELD_MEANINGS = {
    "rub_post": "Только почтовые расходы. Не общая сумма, не исполнительский сбор.",
    "rub_deb": "Основная задолженность за энергию. Не итог с пошлиной/пенями и не остаток всей суммы.",
    "rub_peni": "Только пени или неустойка. Не любая сумма неосновного долга.",
    "rub_poshlina": "Только государственная пошлина.",
    "date_start": "Начало явно указанного периода основной задолженности. Не дата акта/выдачи/начала ИП.",
    "date_end": "Конец явно указанного периода основной задолженности. Не дата акта/окончания ИП.",
    "период_дз_начало": "Начало периода основной задолженности, не периода начисления пеней.",
    "период_дз_оконч": "Конец периода основной задолженности, не дата судебного акта.",
    "дз_осн": "Только основной долг, без пеней и государственной пошлины.",
    "дз_пени": "Только пени или неустойка.",
    "дз_пошлина": "Только государственная пошлина.",
    "IdDebtSum": "Общая сумма взыскания по текущему исполнительному документу.",
    "IdDocNo": "Полный номер исполнительного документа, включая префиксы и год.",
    "IdDocDate": "Дата выдачи исполнительного документа.",
    "IdDeloNo": "Полный номер судебного дела.",
    "IdDeloDate": "Дата судебного акта, не дата выдачи исполнительного документа.",
    "DocDate": "Дата текущего постановления ФССП.",
    "IpNo": "Полный номер текущего исполнительного производства.",
    "DbtrAdr": "Адрес основного должника, не взыскателя или пристава.",
    "DbtrName": "Наименование или ФИО основного должника.",
    "дело_дата": "Дата судебного акта, не дата выдачи исполнительного листа.",
    "дело_номер": "Полный номер судебного дела.",
    "соответчики_кол-во": "Общее количество должников в группе, включая основного должника (семантика образца).",
    "соответчики_фио": "Перечень ФИО должников группы, включая основного должника; без взыскателя.",
}


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    value: str | int | float
    quote: str = Field(min_length=2, max_length=1200)
    page: int = Field(ge=1)

    @field_validator("value")
    @classmethod
    def nonempty_value(cls, value):
        if isinstance(value, str) and (not value.strip() or len(value) > 4000):
            raise ValueError("Пустой кандидат должен быть null; значение слишком длинное.")
        return value


class ModelResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fields: dict[str, Candidate | None]


def extraction_schema(fields: list[str]) -> dict:
    """Closed, nullable field set works with strict JSON Schema providers."""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "fields": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    name: {
                        "description": FIELD_MEANINGS.get(name, f"Поле «{name}» основного должника."),
                        "anyOf": [{"$ref": "#/$defs/Candidate"}, {"type": "null"}],
                    }
                    for name in fields
                },
                "required": fields,
            }
        },
        "required": ["fields"],
        "$defs": {"Candidate": Candidate.model_json_schema()},
    }


def normalized(value: object) -> str:
    return re.sub(r"\s+", " ", str(value)).strip().casefold().replace("ё", "е")


def supported(value: object, quote: str) -> bool:
    text = normalized(quote)
    v = normalized(value)
    # Standard ISO-date and decimal conversions are allowed, free inference is not.
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        try:
            date = datetime.strptime(v, "%Y-%m-%d").strftime("%d.%m.%Y")
            return bool(re.search(r"(?<!\d)(?:" + re.escape(date) + "|" + re.escape(v) + r")(?!\d)", text))
        except ValueError:
            return False
    if re.fullmatch(r"\d+(?:\.\d{1,2})?", v):
        if v.startswith("0") and len(v) > 1 and "." not in v:
            return bool(re.search(r"(?<![\w\d])" + re.escape(v) + r"(?![\w\d])", text))
        try:
            return any(
                Decimal(s.replace(" ", "").replace(",", ".")) == Decimal(v)
                for s in re.findall(r"(?<![\w.,])[-+]?\d+(?: \d{3})*(?:[.,]\d+)?(?![\w.,])", text)
            )
        except InvalidOperation:
            return False
    return bool(re.search(r"(?<!\w)" + re.escape(v) + r"(?!\w)", text))


def semantic_support(key: str, value: object, quote: str) -> bool:
    """Conservative checks of explicit field meaning, independent of corpus answers.

    These anchors are necessary, not sufficient: entity ambiguity still needs review.
    """
    text = normalized(quote)
    if key in {"date_start", "date_end", "период_дз_начало", "период_дз_оконч"}:
        date = r"\d{2}\.\d{2}\.\d{4}(?!\d)"
        period = re.search(rf"период\s*(?:с\s*)?({date})\s*(?:г\.?\s*)?(?:по|до|[-–—])\s*({date})", text)
        if not period or re.search(r"\bпени\b|неустойк", text):
            return False
        endpoint = period.group(1 if key in {"date_start", "период_дз_начало"} else 2)
        try:
            return datetime.strptime(endpoint, "%d.%m.%Y").date().isoformat() == str(value)
        except ValueError:
            return False
    anchors = {
        "rub_post": r"почтов\w*\s+(?:расход\w*|корреспонденц\w*)",
        "rub_peni": r"\bпени\b|неустойк",
        "дз_пени": r"\bпени\b|неустойк",
        "rub_poshlina": r"госпошлин|государственн\w*\s+пошлин",
        "дз_пошлина": r"госпошлин|государственн\w*\s+пошлин",
        "rub_deb": r"основн\w*\s+долг|задолженност\w*\s+за\b",
        "дз_осн": r"основн\w*\s+долг|задолженност\w*\s+за\b",
    }
    if key in anchors and not re.search(anchors[key], text):
        return False
    if key in {"rub_deb", "дз_осн"} and re.search(r"госпошлин|пошлин|\bпени\b|неустойк", text):
        return False
    return True


class ModelAdapter:
    def __init__(self, config: Settings, prompt_builder=build_extraction_prompt):
        self.config = config
        self.prompt_builder = prompt_builder

    def enrich(self, result: ExtractionResult) -> ExtractionResult:
        if self.config.model_provider == "local" or result.table not in ("ocr", "xml"):
            return result
        if self.config.model_provider not in ("openai-compatible", "yandex"):
            result.issues.append(
                Issue(
                    code="model_configuration",
                    message="Неизвестный адаптер модели; сохранён локальный результат.",
                )
            )
            return result
        missing = [key for key, field in result.fields.items() if field.value is None]
        if not missing:
            return result
        schema = extraction_schema(missing)
        try:
            privacy = protect([p.text for p in result.pages], self.config, personal_hints(result.fields))
        except PrivacyUnavailable:
            result.model_run = {
                "status": "failed",
                "profile": self.config.model_profile,
                "schema_version": "1.2",
                "error": "privacy_unavailable",
            }
            result.issues.append(
                Issue(
                    code="privacy_unavailable",
                    message="Маскирование недоступно; запрос модели не выполнялся, локальный результат сохранён.",
                )
            )
            return result
        masked_pages = [
            p.model_copy(update={"text": text}) for p, text in zip(result.pages, privacy.texts, strict=True)
        ]
        prompt = self.prompt_builder(
            masked_pages,
            missing,
            schema,
            self.config.model_max_chars,
            FIELD_MEANINGS,
            self.config.model_prompt_variant,
        )
        prompt.source_fragments = {
            number: [privacy.restore(fragment) for fragment in fragments]
            for number, fragments in prompt.source_fragments.items()
        }
        if not prompt.metadata["context_coverage"]["complete"]:
            result.issues.append(
                Issue(
                    code="model_context_limited",
                    severity="info",
                    message="Контекст модели ограничен: часть текста не передавалась.",
                )
            )
        result.model_run = {
            "profile": self.config.model_profile,
            "model": self.config.model_name,
            "status": "started",
            "schema_version": "1.2",
            "validator_version": "acceptance/1.4",
            **prompt.metadata,
            "privacy": {
                "version": privacy.version,
                "boundary": privacy.boundary,
                "redactions": len(privacy.mapping),
            },
        }
        try:
            raw, metadata = ModelClient(self.config).complete(prompt.messages, schema)
            result.model_run.update(metadata)
            parsed = ModelResponse.model_validate_json(raw)
            accepted, rejected, automatic = 0, 0, 0
            decisions = []
            for key, candidate in parsed.fields.items():
                if candidate is None:
                    continue
                try:
                    candidate = candidate.model_copy(
                        update={
                            "value": privacy.restore_value(candidate.value),
                            "quote": privacy.restore(candidate.quote),
                        }
                    )
                except ValueError:
                    rejected += 1
                    continue
                page = next((p for p in result.pages if p.number == candidate.page), None)
                identifier_supported = key not in IDENTIFIER_FIELDS or (
                    isinstance(candidate.value, str)
                    and bool(
                        re.search(
                            r"(?<![\w/-])" + re.escape(normalized(candidate.value)) + r"(?![\w/-])",
                            normalized(candidate.quote),
                        )
                    )
                )
                if (
                    key not in missing
                    or page is None
                    or normalized(candidate.quote) not in normalized(page.text)
                    or not any(
                        normalized(candidate.quote) in normalized(fragment)
                        for fragment in prompt.source_fragments.get(candidate.page, [])
                    )
                    or not supported(candidate.value, candidate.quote)
                    or not identifier_supported
                ):
                    rejected += 1
                    result.issues.append(
                        Issue(
                            code="model_ungrounded",
                            message=f"Ответ модели для «{key}» не подтверждён источником и отклонён.",
                            field=key,
                        )
                    )
                    continue
                try:
                    value = validate_value(key, candidate.value)
                except ValueError:
                    rejected += 1
                    result.issues.append(
                        Issue(
                            code="model_invalid_value",
                            field=key,
                            message=f"Кандидат модели для «{key}» отклонён проверкой формата.",
                        )
                    )
                    continue
                if not semantic_support(key, value, candidate.quote):
                    rejected += 1
                    result.issues.append(
                        Issue(
                            code="model_semantic_mismatch",
                            field=key,
                            message=f"Цитата не подтверждает назначение поля «{key}»; кандидат отклонён.",
                        )
                    )
                    continue
                accepted += 1
                verified = automatic_acceptance(result, key, value, candidate.quote, candidate.page)
                automatic += bool(verified)
                decisions.append(
                    {"field": key, "automatic": bool(verified), "reason": verified or "needs_semantic_review"}
                )
                result.fields[key] = ExtractedField(
                    value=value,
                    confidence=0.9 if verified else 0.7,
                    status="extracted" if verified else "uncertain",
                    evidence=Evidence(
                        page=candidate.page,
                        quote=candidate.quote,
                        method="llm+verified_rule" if verified else "llm",
                    ),
                )
            result.engine = f"local+{self.config.model_provider}:{self.config.model_name}"
            result.model_run.update(
                status="completed",
                accepted=accepted,
                rejected=rejected,
                automatic_acceptances=automatic,
                decisions=decisions,
            )
        except (ModelError, ValueError, KeyError, IndexError, TypeError) as error:
            # Do not leak provider bodies, tokens, or document text to client error messages.
            result.issues.append(
                Issue(
                    code="model_unavailable",
                    message="Модель недоступна или вернула неверный JSON. Локальное извлечение сохранено.",
                )
            )
            result.model_run.update(
                status="failed", error=str(error) if isinstance(error, ModelError) else "invalid_json"
            )
        return result
