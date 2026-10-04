import re
from datetime import date
from decimal import Decimal, InvalidOperation

from app.domain import ExtractionResult, Issue

MONEY_FIELDS = {
    "дз_осн",
    "дз_пени",
    "дз_пошлина",
    "IdDebtSum",
    "rub_deb",
    "rub_peni",
    "rub_poshlina",
    "rub_post",
}
DATE_FIELDS = {
    "дата рождения",
    "дело_дата",
    "период_дз_начало",
    "период_дз_оконч",
    "DocDate",
    "IdDocDate",
    "IdDeloDate",
    "date_start",
    "date_end",
}


def validate_value(key: str, value):
    if value is None or value == "":
        return None
    if key in DATE_FIELDS:
        return date.fromisoformat(str(value)).isoformat()
    if key in MONEY_FIELDS:
        try:
            number = Decimal(str(value).replace(" ", "").replace(",", "."))
            if not number.is_finite() or number < 0 or number > Decimal("1000000000000"):
                raise ValueError("Сумма вне допустимого диапазона")
            return float(number.quantize(Decimal(".01")))
        except InvalidOperation as exc:
            raise ValueError("Ожидается денежная сумма") from exc
    if key == "соответчики_кол-во":
        if not re.fullmatch(r"\d+", str(value)) or not 1 <= int(value) <= 10000:
            raise ValueError("Количество должников должно быть положительным целым числом")
        return int(value)
    return str(value).strip()


def validate_result(result: ExtractionResult) -> ExtractionResult:
    for key, field in result.fields.items():
        if field.value is None:
            field.status = "missing"
            continue
        try:
            field.value = validate_value(key, field.value)
        except ValueError:
            field.value = None
            field.status = "uncertain"
            result.issues.append(
                Issue(code="invalid_value", field=key, message=f"Поле «{key}» не прошло проверку формата.")
            )
        if field.evidence.page:
            page = next((p for p in result.pages if p.number == field.evidence.page), None)
            if page and page.method == "ocr":
                field.evidence.method = (
                    "ocr+" + field.evidence.method
                    if not field.evidence.method.startswith("ocr")
                    else field.evidence.method
                )
                field.confidence = min(field.confidence, page.confidence or 0)
        if field.confidence < 0.8 and field.status == "extracted":
            field.status = "uncertain"
    for start, end in (("период_дз_начало", "период_дз_оконч"), ("date_start", "date_end")):
        a, b = result.fields.get(start), result.fields.get(end)
        if a and b and a.value and b.value and str(a.value) > str(b.value):
            result.issues.append(
                Issue(
                    code="reversed_period",
                    field=start,
                    message="Начало периода позже окончания; проверьте источник.",
                )
            )
            a.status = b.status = "uncertain"
    total = result.fields.get("IdDebtSum")
    components = [result.fields[k] for k in ("rub_deb", "rub_peni", "rub_poshlina") if k in result.fields]
    known = [f for f in components if f.value is not None]
    if total and total.value is not None and known:
        amount = sum(Decimal(str(f.value)) for f in known)
        if amount > Decimal(str(total.value)) + Decimal("0.01"):
            result.issues.append(
                Issue(
                    code="debt_components_exceed_total",
                    field="IdDebtSum",
                    message="Компоненты взыскания превышают указанную общую сумму; проверьте источник и назначение сумм.",
                )
            )
            for field in [total, *known]:
                field.status = "uncertain"
    if result.model_run:
        result.model_run["automatic_acceptances"] = sum(
            f.status == "extracted" and "verified_rule" in f.evidence.method for f in result.fields.values()
        )
    if any(f.status == "uncertain" for f in result.fields.values()):
        result.issues.append(
            Issue(code="uncertain_fields", message="Есть значения, требующие подтверждения оператором.")
        )
    if not any(p.text.strip() for p in result.pages):
        result.issues.append(
            Issue(
                code="empty_document",
                message="Не удалось получить читаемый текст документа.",
                severity="error",
            )
        )
    return result
