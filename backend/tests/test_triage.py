from pathlib import Path

import pymupdf
import pytest
from app.domain import PageText
from app.extraction.triage import find_markers


def markers(text):
    return {match.marker_id for match in find_markers([PageText(number=1, text=text)])}


@pytest.mark.parametrize(
    ("marker", "text"),
    [
        (1, "В удовлетворении остальной части первоначальных исковых требований отказать."),
        (2, "Исковое заявление оставить\nбез движения."),
        (2, "Оставить исковое заявление без движения."),
        (3, "Возвратить АО «Заря» из федерального бюджета 100 рублей государственной пошлины."),
        (4, "Исковое заявление возвратить заявителю."),
        (5, "Оставить исковое заявление без рассмотрения."),
        (6, "В иске отказать."),
        (6, "В удовлетворении исковых требований отказать."),
        (7, "Решение Арбитражного суда по делу № А1-10/2026 отменить."),
        (8, "Дело направить на новое рассмотрение в суд первой инстанции."),
        (9, "Производство по настоящему делу прекратить."),
        (10, "Утвердить мировое соглашение, заключенное сторонами."),
    ],
)
def test_operative_variants(marker, text):
    assert marker in markers("О П Р Е Д Е Л И Л :\n" + text)


@pytest.mark.parametrize(
    "text",
    [
        "Истец просит решение суда отменить. Постановил: решение оставить без изменения.",
        "В иске отказать — просил ответчик. Решил: требования удовлетворить полностью.",
        "Определил: Суд разъясняет, что заявитель вправе просить заявление оставить без движения.",
        "Решил: взыскать 100 рублей. Решение может быть обжаловано. Апелляция может решение отменить.",
        "Решил: решение суда не отменить.",
        "Определил: не утвердить мировое соглашение.",
        "Истец просит утвердить мировое соглашение.",
        "Определил: ходатайство о том, чтобы решение отменить, оставить без удовлетворения.",
        "Решение отменить нельзя.",
        "Согласно закону производство по делу прекратить при данных условиях.",
        "Судебный приказ отменяется при поступлении возражений в установленный срок.",
        "Постановил: Исполнительное производство окончить. Отменить меры принудительного исполнения.",
        "Определил: Если недостатки не будут устранены, заявление возвратить заявителю.",
    ],
)
def test_requests_quotes_and_appeal_rights_do_not_route(text):
    assert markers(text) == set()


def test_cross_page_phrase_retains_first_page():
    found = find_markers(
        [
            PageText(number=2, text="Суд определил: Производство по делу"),
            PageText(number=3, text="прекратить. Решение может быть обжаловано."),
        ]
    )
    assert [(item.marker_id, item.page) for item in found] == [(9, 2)]


def test_supplied_legal_acts_recall():
    root = Path(__file__).parents[2]
    expected = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 5, 7: 6, 8: 7, 9: 8, 10: 9, 11: 10}
    for number, marker_id in expected.items():
        path = root / "data/legal_acts" / f"Акт_{number:02}.pdf"
        with pymupdf.open(path) as pdf:
            pages = [PageText(number=index + 1, text=page.get_text()) for index, page in enumerate(pdf)]
        result = find_markers(pages)
        assert marker_id in {item.marker_id for item in result}, path.name
        assert all(item.quote and item.page > 0 for item in result)
