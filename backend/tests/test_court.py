"""Behavior tests use new facts, not expected answers from the development corpus."""

import pytest
from app.domain import OCR_COLUMNS, PageText
from app.extraction.court import extract_court, normalize_name, parse_date


def extract(text: str, name="unseen.pdf"):
    return extract_court([PageText(number=1, text=text)], name)


def value(result, field):
    return result.fields[field].value


def order(body):
    return "СУДЕБНЫЙ ПРИКАЗ 12 сентября 2026 года Дело № 2-123/2026 Мировой судья РЕШИЛ: " + body


def writ(body, card=None):
    return (
        "Исполнительный лист № 2-987/2026 Выдан: 22.10.2026. "
        "Выдан органом: районный суд по делу (материалам делам) № 2-987/2026 от 05.09.2026. "
        "Взыскателем по исполнительному документу является: юридическое лицо АО Свет ИНН 9999999999. "
        "Должником по исполнительному документу является: физическое лицо "
        + (
            card
            or "Сидоров Иван Петрович, ИНН 001122334455, род. 04.05.1975, адрес: ул. Северная, д. 12 Б, кв. 7."
        )
        + " Орган (должностное лицо), РЕШИЛ (ОПРЕДЕЛИЛ, ПОСТАНОВИЛ): "
        "Точная формулировка предмета исполнения: " + body
    )


def test_order_does_not_borrow_creditor_identifiers_and_normalizes_inflection():
    result = extract(
        order(
            "Взыскать солидарно с должников Сидорова Ивана Петровича, 04.05.1975 года рождения, "
            "Сидоровой Елены Андреевны, 06.03.1977 года рождения, адрес: ул. Северная, д. 12 Б, кв. 7, "
            "в пользу АО Свет ИНН 9999999999 задолженность за период с 01.01.2024 по 31.12.2025 "
            "в размере 14 567 руб. 08 коп., пени в размере 0 руб., государственная пошлина 800 руб."
        )
    )
    assert result.document_type == "court_order"
    assert list(result.fields) == OCR_COLUMNS
    assert value(result, "фио") == "Сидоров Иван Петрович"
    assert value(result, "инн") is None
    assert value(result, "снилс") is None
    assert value(result, "дом") == "12/Б"
    assert value(result, "дз_осн") == 14567.08
    assert value(result, "дз_пени") == 0.0
    assert value(result, "дело_дата") == "2026-09-12"
    assert value(result, "соответчики_кол-во") == 2
    assert result.fields["дз_осн"].evidence.page == 1
    assert "14 567 руб. 08 коп." in result.fields["дз_осн"].evidence.quote


def test_electronic_writ_uses_case_date_card_identity_and_keeps_leading_zeroes():
    result = extract(
        writ(
            "Взыскать с Сидорова Ивана Петровича, 04.05.1975 года рождения "
            "(паспорт 0123 004567) в пользу АО Свет задолженность за период с 01.02.2025 по 01.03.2025 "
            "в размере 1500 рублей 50 копеек, пени в размере 30 рублей, судебные расходы 100 рублей."
        )
    )
    assert result.document_type == "execution_writ"
    assert value(result, "тип документа") == "ИЛ эл"
    assert value(result, "дело_дата") == "2026-09-05"
    assert value(result, "инн") == "001122334455"
    assert value(result, "паспорт") == "0123 004567"
    assert value(result, "дз_пошлина") is None
    assert any(issue.code == "unallocated_legal_costs" for issue in result.issues)


def test_missing_birth_date_is_not_taken_from_next_debtor():
    result = extract(
        order(
            "Взыскать с Сидорова Ивана Петровича, дата рождения неразборчива, "
            "Сидоровой Елены Андреевны, 06.03.1977 года рождения, "
            "в пользу АО Свет задолженность в размере 100 руб."
        )
    )
    assert value(result, "дата рождения") is None
    assert result.fields["дата рождения"].status == "missing"


def test_conflicting_identifier_uses_card_but_requires_review():
    result = extract(
        writ(
            "Взыскать с Сидорова Ивана Петровича, 04.05.1975 года рождения "
            "(ИНН 112233445566) в пользу АО Свет задолженность в размере 500 руб."
        )
    )
    assert value(result, "инн") == "001122334455"
    assert result.fields["инн"].status == "uncertain"
    assert any(issue.code == "conflicting_identifier" for issue in result.issues)


def test_co_defendant_identifier_is_not_reported_as_main_debtor_conflict():
    result = extract(
        writ(
            "Взыскать солидарно с Сидорова Ивана Петровича, 04.05.1975 года рождения, "
            "Петрова Олега Николаевича (ИНН 112233445566) в пользу АО Свет задолженность в размере 500 руб."
        )
    )
    assert not any(issue.code == "conflicting_identifier" for issue in result.issues)


def test_passport_is_attached_to_same_person_not_first_quoted_person():
    result = extract(
        writ(
            "Взыскать солидарно с Петрова Олега Николаевича (паспорт 0123 004567), "
            "Сидорова Ивана Петровича (паспорт 0789 006543) в пользу АО Свет задолженность 900 руб."
        )
    )
    assert value(result, "паспорт") == "0789 006543"


def test_printed_writ_ambiguity_and_evidence_page_are_preserved():
    result = extract_court(
        [
            PageText(number=1, text="ИСПОЛНИТЕЛЬНЫЙ ЛИСТ Дело № 2-19/2026 05.09.2026 Мировой судья"),
            PageText(
                number=3,
                text="Взыскать солидарно с Сидорова Ивана Петровича, Петрова Олега Николаевича в пользу АО Свет задолженность 200 рублей.",
            ),
            PageText(
                number=5,
                text="Сидоров Иван Петрович, 04.05.1975 г.р. Прож.: г. Тест, ул. Северная, 12-7. Место работы не установлено. Петров Олег Николаевич, дата рождения неразборчива. Прож.: г. Тест, ул. Северная, 12-7. Место работы не установлено.",
            ),
        ],
        "scan.pdf",
    )
    assert value(result, "соответчики_кол-во") == 2
    assert result.fields["фио"].status == "uncertain"
    assert result.fields["дата рождения"].evidence.page == 5
    assert result.fields["дз_осн"].evidence.page == 3
    assert any(issue.code == "ambiguous_main_debtor" for issue in result.issues)


def test_monetary_ocr_repair_is_uncertain_and_not_silent():
    result = extract(
        writ(
            "Взыскать с Сидорова Ивана Петровича в пользу АО Свет задолженность 100 рублей, расходы по оплате государственной пошлины в размере!0 538 рублей."
        )
    )
    assert value(result, "дз_пошлина") == 10538
    assert result.fields["дз_пошлина"].status == "uncertain"
    assert any(issue.code == "ocr_amount_repair" for issue in result.issues)


def test_filename_does_not_affect_document_classification_or_values():
    text = order("Взыскать с Сидорова Ивана Петровича в пользу АО Свет задолженность 500 руб.")
    a, b = extract(text, "ocr_001.pdf"), extract(text, "arbitrary.xml.pdf")
    assert a.document_type == b.document_type
    assert {k: v.value for k, v in a.fields.items() if k != "Файл"} == {
        k: v.value for k, v in b.fields.items() if k != "Файл"
    }


def test_unknown_and_general_legal_act_do_not_receive_invented_fields():
    assert extract("Случайная заметка о задолженности").document_type == "unknown"
    result = extract("ОПРЕДЕЛЕНИЕ. Районный суд рассмотрел заявление об отмене судебного приказа.")
    assert result.document_type == "legal_act"
    assert value(result, "фио") is None


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("Учебниковой Ксении Максимовны", "Учебникова Ксения Максимовна"),
        ("Макетнова Леонтия Степановича", "Макетнов Леонтий Степанович"),
        ("Наборцовой (Макетниковой) Софье Савельевне", "Наборцова Софья Савельевна"),
    ],
)
def test_normalization_handles_anonymized_surnames(source, expected):
    assert normalize_name(source) == expected


@pytest.mark.parametrize(
    "source", ["31.02.2024", "35.01.2026", "10.10.0026", "01.11.20217", "123.01.2026", "unknown"]
)
def test_invalid_dates_remain_missing(source):
    assert parse_date(source) is None


def test_supplementary_heading_recovers_number_without_duplicating_people():
    result = extract_court(
        [
            PageText(
                number=1,
                text="ИСПОЛНИТЕЛЬНЫЙ ЛИСТ Дело № нечитаемо 05.09.2026 Мировой судья\n[Повторное OCR верхней части страницы]\nИСПОЛНИТЕЛЬНЫЙ ЛИСТ Дело № 2-31/2026 05.09.2026 Мировой судья",
            ),
            PageText(
                number=3,
                text="Взыскать с Сидорова Ивана Петровича в пользу АО Свет задолженность 200 рублей.",
            ),
        ],
        "scan.pdf",
    )
    assert value(result, "дело_номер") == "2-31/2026"
    assert value(result, "соответчики_кол-во") == 1
    assert result.fields["дело_номер"].evidence.page == 1
    assert result.fields["дело_номер"].evidence.method == "ocr_heading"


def test_supplementary_heading_conflict_preserves_primary_value_and_flags_it():
    result = extract(
        order("Взыскать с Сидорова Ивана Петровича в пользу АО Свет задолженность 500 руб.")
        + "\n[Повторное OCR верхней части страницы]\nСУДЕБНЫЙ ПРИКАЗ 13 сентября 2026 года Дело № 2-123/2026 Мировой судья"
    )
    assert value(result, "дело_дата") == "2026-09-12"
    assert result.fields["дело_дата"].status == "uncertain"
    assert any(issue.code == "conflicting_ocr_heading" for issue in result.issues)


def test_legal_act_mentions_writ_without_becoming_a_writ():
    result = extract("ОПРЕДЕЛЕНИЕ. Районный суд определил отозвать исполнительный лист, выданный ранее.")
    assert result.document_type == "legal_act"
