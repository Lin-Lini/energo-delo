"""Accept independently verifiable expense labels; review ambiguous and critical facts."""

import re
from decimal import Decimal, InvalidOperation

from app.domain import ExtractionResult

EXPENSE_LABELS = {
    "rub_post": r"почтов\w*\s+расход\w*",
    "rub_poshlina": r"(?:госпошлин\w*|государственн\w*\s+пошлин\w*)",
    "дз_пошлина": r"(?:госпошлин\w*|государственн\w*\s+пошлин\w*)",
    "rub_peni": r"(?:\bпени\b|неустойк\w*)",
    "дз_пени": r"(?:\bпени\b|неустойк\w*)",
}
AMOUNT = r"(?P<amount>\d+(?:[ \u00a0]\d{3})*(?:[.,]\d{1,2})?)(?![\d.,])"
CONNECTOR = r"\s*(?:[:=—–]\s*)?(?:(?:в\s+(?:размере|сумме)|составля\w*)\s*)?"


def expense_amounts(label: str, text: str) -> set[Decimal]:
    found = set()
    currency = r"\s*(?:руб(?:ль|ля|лей)?\.?(?!\w)|₽)"
    for match in re.finditer(r"(?<!\w)" + label + CONNECTOR + AMOUNT + currency, text.casefold()):
        try:
            value = match.group("amount").replace(" ", "").replace("\u00a0", "").replace(",", ".")
            found.add(Decimal(value))
        except InvalidOperation:
            continue
    return found


def automatic_acceptance(result: ExtractionResult, key: str, value, quote: str, page_number: int) -> str:
    """Return a rule-verification reason, never a model's self-reported confidence.

    This checks only a narrow class of expense amounts. Principal debt, identifiers,
    entity roles and dates still need review unless ordinary extraction resolved them.
    """
    label = EXPENSE_LABELS.get(key)
    coverage = (result.model_run or {}).get("context_coverage", {})
    page = next((p for p in result.pages if p.number == page_number), None)
    if not label or not coverage.get("complete") or page is None:
        return ""
    if any(not p.text.strip() for p in result.pages):
        return ""
    if any(p.method == "ocr" and (p.confidence is None or p.confidence < 0.8) for p in result.pages):
        return ""
    # Multiple debtors or proceedings need an entity resolver, not a label shortcut.
    group = result.fields.get("соответчики_кол-во")
    if result.table == "ocr" and (not group or group.value not in (1, "1")):
        return ""
    if group and group.value not in (None, 1, "1"):
        return ""
    text = "\n".join(p.text for p in result.pages)
    # A selected quote can omit a preceding negation or a historical context.
    # An unreadable competing page can hide those cues too; all pages matter.
    if re.search(r"не\s+(?:взыск|подлеж)|отмен\w*|ранее|образец|пример|цитат", text.casefold()):
        return ""
    if len(set(re.findall(r"\b\d{3,}/\d{2}/\d{5,}-ип\b", text.casefold()))) > 1:
        return ""
    amount = Decimal(str(value))
    if expense_amounts(label, quote) == {amount} and expense_amounts(label, text) == {amount}:
        return "unique_expense_label_and_amount"
    return ""
