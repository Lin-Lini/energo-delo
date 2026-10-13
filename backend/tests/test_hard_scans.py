import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2]))
from app.privacy import mask_texts

from scripts.hard_scan_analysis import analyze, evidence_supported, field, score
from scripts.hard_scan_api import decode
from scripts.research_api import ReservationBudget


def page(text, number=1):
    return {"page": number, "text": text}


def test_main_date_after_motivated_date_and_no_fee_as_debt():
    pages = [
        page(
            "Мотивированное решение изготовлено 28 апреля 2026 года. Дело № 2-459/2026. "
            "РЕШЕНИЕ 14 апреля 2026 года. Рассмотрев дело."
        ),
        page(
            "Просит взыскать долг 9000 рублей. РЕШИЛ: Обязать ответчика предоставить воду. "
            "Взыскать государственную пошлину 3000 рублей. Решение может быть обжаловано.",
            9,
        ),
    ]
    fields = analyze(pages)["fields"]
    assert fields["act_date"]["value"] == "2026-04-14"
    assert fields["case_number"]["value"] == "2-459/2026"
    assert fields["disposition"]["value"] == "obligation_ordered"
    assert fields["awarded_fee_rub"]["value"] == 3000
    assert fields["awarded_principal_rub"]["state"] == "absent"
    assert fields["awarded_fee_rub"]["page"] == 9


def test_last_female_operative_heading_ignores_quoted_previous_judgment():
    pages = [
        page("Дело 33-99/16. 24 февраля 2016 года. РЕШИЛ: Взыскать долг 100 рублей."),
        page("Определила: Решение оставить без изменения. Определение может быть обжаловано.", 7),
    ]
    fields = analyze(pages)["fields"]
    assert fields["disposition"]["value"] == "upheld"
    assert fields["awarded_principal_rub"]["state"] == "absent"
    assert fields["awarded_fee_rub"]["state"] == "absent"


def test_unsectioned_requests_are_unresolved_not_correct_absences():
    fields = analyze([page("Истец просит иск удовлетворить и взыскать долг 500 рублей.")])["fields"]
    assert all(f["state"] == "uncertain" for f in fields.values())
    assert score({"state": "absent", "value": None}, fields["awarded_fee_rub"]) == "abstained"
    assert score({"state": "absent", "value": None}, field(state="absent"), failed=True) == "failed"


def test_money_with_spelled_out_parenthesis_and_multiple_claim_roles():
    fields = analyze(
        [page("Р Е Ш И Л: Взыскать госпошлину 300 (триста) рублей. Взыскать основной долг 1 250,75 рублей.")]
    )["fields"]
    assert fields["awarded_fee_rub"]["value"] == 300
    assert fields["awarded_principal_rub"]["value"] == 1250.75


def test_partial_outcome_takes_precedence_and_digit_guess_has_no_support():
    pages = [page("Дело № 2-12/2020. РЕШИЛ: Иск удовлетворить частично.")]
    assert analyze(pages)["fields"]["disposition"]["value"] == "partial_grant"
    assert not evidence_supported("case_number", field("2-72/2020", 1, "2-12/2020"), pages)
    assert not evidence_supported("act_date", field("2020-01-01", 1, "РЕШИЛ"), pages)


def test_empty_ocr_never_invents_fact():
    assert all(x["value"] is None for x in analyze([page("")])["fields"].values())


def test_incorrect_absence_is_an_error_not_an_abstention():
    gold = {"state": "present", "value": 300}
    assert score(gold, field(state="absent")) == "wrong"
    assert score(gold, field()) == "abstained"


def test_masked_amounts_restore_and_fake_quotes_remain_unsupported():
    pages = [page("РЕШИЛ: Взыскать пошлину 300 рублей.")]
    masked = mask_texts([p["text"] for p in pages])
    token = next(k for k, v in masked.mapping.items() if "300" in v["raw"])
    result = {
        name: field(state="absent")
        for name in ("case_number", "act_date", "disposition", "awarded_fee_rub", "awarded_principal_rub")
    }
    result["awarded_fee_rub"] = field(token, 1, masked.texts[0])
    parsed = decode(json.dumps({"fields": result}), masked, pages)
    assert parsed["awarded_fee_rub"]["value"] == 300
    assert parsed["awarded_fee_rub"]["supported"]
    result["awarded_fee_rub"]["quote"] = "Взыскать пошлину 900 рублей."
    parsed = decode(json.dumps({"fields": result}), masked, pages)
    assert not parsed["awarded_fee_rub"]["supported"]


def test_generic_budget_reserves_before_dispatch_and_halts_unknown_usage():
    budget = ReservationBudget(1, 50, 300, 1024)
    reservation = budget.reserve([{"role": "user", "content": "Тест"}], {})
    assert reservation["reserved_rub"] > 0.3
    with pytest.raises(ValueError):
        budget.reserve([{"role": "user", "content": "я" * 10000}], {})
    assert budget.observe({}) == ["usage_unavailable"]
    with pytest.raises(ValueError):
        budget.reserve([], {})


def test_retention_does_not_treat_attached_year_unit_as_missing_digit():
    from scripts.hard_scan_analysis import retained_mention

    assert retained_mention("Дело №2-12/201 8г.", "2-12/2018")
    assert retained_mention("24 февраля 2016г.", "24 февраля 2016")
    assert not retained_mention("24 февраля 20160г.", "24 февраля 2016")
    assert not retained_mention("2a-297/2016", "2а-297/2016")
