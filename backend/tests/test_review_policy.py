import pytest
from app.domain import ExtractedField, ExtractionResult, PageText
from app.review_policy import automatic_acceptance
from app.validation import validate_result


def document(text, **page_options):
    return ExtractionResult(
        pages=[PageText(number=1, text=text, **page_options)],
        model_run={"context_coverage": {"complete": True}},
    )


def test_unique_expense_is_verified_without_model_confidence():
    text = "Взыскать почтовые расходы в размере 1 250,50 руб."
    assert automatic_acceptance(document(text), "rub_post", 1250.5, text, 1)


@pytest.mark.parametrize(
    "text",
    [
        "Почтовые расходы 150 руб. Общая сумма взыскания 500 руб.",
        "Почтовые расходы 500 руб. Почтовые расходы 150 руб.",
        "Почтовые расходы -500 руб.",
        "Почтовые расходы 500.000 руб.",
        "Почтовые расходы 500 рублейэквивалент.",
        "Ранее взысканы почтовые расходы 500 руб.",
        "Не взыскивать почтовые расходы 500 руб.",
    ],
)
def test_ambiguous_or_wrong_expense_needs_review(text):
    assert not automatic_acceptance(document(text), "rub_post", 500, text, 1)


def test_unseen_conflicting_amount_prevents_automatic_acceptance():
    quote = "Государственная пошлина 500 руб."
    doc = document(quote + "\nГосударственная пошлина 900 руб.")
    assert not automatic_acceptance(doc, "rub_poshlina", 500, quote, 1)


@pytest.mark.parametrize("field", ["rub_deb", "дз_осн", "инн", "IdDebtSum", "date_start"])
def test_critical_or_entity_dependent_fields_are_not_auto_accepted(field):
    text = "Основной долг 500 руб."
    assert not automatic_acceptance(document(text), field, 500, text, 1)


def test_multiple_debtors_and_partial_context_require_review():
    text = "Почтовые расходы 500 руб."
    doc = document(text)
    doc.fields["соответчики_кол-во"] = ExtractedField(value=2)
    assert not automatic_acceptance(doc, "rub_post", 500, text, 1)
    doc.fields = {}
    doc.model_run["context_coverage"]["complete"] = False
    assert not automatic_acceptance(doc, "rub_post", 500, text, 1)


def test_low_quality_ocr_requires_review():
    text = "Пени 500 руб."
    doc = document(text, method="ocr", confidence=0.5)
    assert not automatic_acceptance(doc, "rub_peni", 500, text, 1)


def test_selected_quote_cannot_hide_negation_outside_it():
    quote = "Почтовые расходы 500 руб."
    doc = document("Не взыскивать следующие суммы.\n" + quote)
    assert not automatic_acceptance(doc, "rub_post", 500, quote, 1)


def test_unreadable_other_page_prevents_automatic_acceptance():
    quote = "Почтовые расходы 500 руб."
    doc = document(quote)
    doc.pages.append(PageText(number=2, text="спорный текст", method="ocr", confidence=0.3))
    assert not automatic_acceptance(doc, "rub_post", 500, quote, 1)


def test_several_proceedings_require_review():
    text = "Пени 500 руб. ИП 12345/24/50000-ИП и 67890/24/50000-ИП."
    assert not automatic_acceptance(document(text), "rub_peni", 500, text, 1)


def test_unresolved_court_debtor_group_prevents_auto_acceptance():
    text = "Пени 500 руб."
    doc = document(text)
    doc.table = "ocr"
    assert not automatic_acceptance(doc, "дз_пени", 500, text, 1)


def test_component_arithmetic_prevents_automatic_approval_without_discarding_values():
    doc = document("Основной долг 900 руб., пошлина 200 руб. Общая сумма 1000 руб.")
    doc.fields = {
        key: ExtractedField(value=value, status="extracted", confidence=0.9)
        for key, value in {"IdDebtSum": 1000, "rub_deb": 900, "rub_poshlina": 200}.items()
    }
    result = validate_result(doc)
    assert result.fields["rub_poshlina"].value == 200
    assert all(f.status == "uncertain" for f in result.fields.values())
    assert any(i.code == "debt_components_exceed_total" for i in result.issues)
