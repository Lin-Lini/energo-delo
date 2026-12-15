import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).parents[2]))
from scripts.scan_layout_research import analyze, case_candidates, gutter, ordered_regions, supported


def page(text):
    return {"page": 1, "text": text}


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Дело №2-127/2022", "2-127/2022"),
        ("Дело 2a-297/2016", "2а-297/2016"),
        ("2-2026/201 8г.", "2-2026/2018"),
        ("33-946/16", "33-946/16"),
    ],
)
def test_case_typography_and_scoped_homoglyph(text, expected):
    pages = [page(text)]
    item = analyze(pages)["fields"]["case_number"]
    assert item["value"] == expected
    assert supported("case_number", item, pages)


@pytest.mark.parametrize(
    "text", ["N62-2990/2022", "No2-2990/2022", "2-127/20223", "2-127/202 23", "2-127/2O22", "X2-127/2022"]
)
def test_no_prefix_or_digit_guess(text):
    assert case_candidates(text) == []


def test_conflicting_cases_abstain_and_body_case_is_not_header():
    assert analyze([page("Дело 2-1/2022, дело 2-2/2022")])["fields"]["case_number"]["state"] == "uncertain"
    assert (
        analyze([page("РЕШЕНИЕ. Рассмотрев жалобу по делу 2-1/2022")])["fields"]["case_number"]["state"]
        == "uncertain"
    )


def test_conflicting_date_abstains_without_title_or_in_narrative():
    for text in [
        "РЕШЕНИЕ 12 мая 2022. 5 сентября 2022. Рассмотрев дело.",
        "12 мая 2022 года.",
        "РЕШЕНИЕ. Рассмотрев дело от 12 мая 2022 года.",
    ]:
        assert analyze([page(text)])["fields"]["act_date"]["state"] == "uncertain"


def test_motivated_and_attorney_dates_are_not_act_dates():
    text = "Мотивированное решение изготовлено 28 апреля 2026. РЕШЕНИЕ 14 апреля 2026 года. В составе суда. Доверенность от 12 мая 2022."
    assert analyze([page(text)])["fields"]["act_date"]["value"] == "2026-04-14"


def test_first_logical_page_preserves_physical_evidence_anchor():
    p = page("РЕШЕНИЕ 5 сентября 2022 года.\nДоверенность от 12 мая 2022 года.")
    p["logical_regions"] = [
        {"text": "РЕШЕНИЕ 5 сентября 2022 года."},
        {"text": "Доверенность от 12 мая 2022 года."},
    ]
    item = analyze([p])["fields"]["act_date"]
    assert (item["value"], item["page"]) == ("2022-09-05", 1)
    assert supported("act_date", item, [p])


def test_unreadable_disposition_not_downgraded_to_obligation():
    text = "РЕШИЛ: Исковые требования удавлстворить. Обязать ответчика опубликовать решение."
    assert analyze([page(text)])["fields"]["disposition"]["state"] == "uncertain"
    assert (
        analyze([page("РЕШИЛ: Обязать ответчика подать воду.")])["fields"]["disposition"]["value"]
        == "obligation_ordered"
    )


def test_gutter_gate_and_column_order_preserve_all_boxes():
    im = Image.new("L", (1400, 1000), 255)
    draw = ImageDraw.Draw(im)
    draw.rectangle((100, 100, 600, 130), fill=0)
    draw.rectangle((800, 60, 1300, 90), fill=0)
    lines = [
        {"text": "right", "bbox_pixels": [800, 60, 1300, 90]},
        {"text": "left", "bbox_pixels": [100, 100, 600, 130]},
    ]
    decision = gutter(im, lines)
    assert decision["accepted"]
    regions = ordered_regions(lines, decision["cut_x"], *im.size)
    assert [r["text"] for r in regions] == ["left", "right"]
    assert not gutter(im, lines + [{"text": "crossing", "bbox_pixels": [0, 400, 1400, 430]}])["accepted"]
    assert gutter(Image.new("L", (1400, 1000), 255), [])["reason"] == "blank"
    assert not gutter(Image.new("L", (1000, 1400), 255), [])["accepted"]


def test_number_normalization_does_not_support_changed_digit():
    p = page("Дело 2a-297/2016")
    item = analyze([p])["fields"]["case_number"]
    item["value"] = "2а-797/2016"
    assert not supported("case_number", item, [p])


def test_repaired_line_boundary_does_not_absorb_next_uid_or_date():
    from scripts.scan_case_boundary_repair import analyze as repaired

    for following in ("24RS0002-01-2022-003541-21", "5 сентября 2022 года"):
        p = page("№2-2990/2022\n" + following + "\nРЕШЕНИЕ")
        assert repaired([p])["fields"]["case_number"]["value"] == "2-2990/2022"
    assert repaired([page("Дело 2-127/202 23")])["fields"]["case_number"]["state"] == "uncertain"
