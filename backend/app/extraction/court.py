"""Extract court-document fields from page text, retaining source evidence.

The parser follows semantic sections (debtor card, operative part, case heading),
not filenames or the development answer tables. Unknown values remain null.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from functools import lru_cache

from app.domain import OCR_COLUMNS, Evidence, ExtractedField, ExtractionResult, Issue, PageText

SUPPLEMENT_MARKER = "[Повторное OCR верхней части страницы]"
REGION_MARKER = "[Дополнительное OCR области]"


def primary_text(text: str) -> str:
    return text.split(REGION_MARKER, 1)[0].split(SUPPLEMENT_MARKER, 1)[0].strip()


DATE = r"(?<!\d)\d{1,2}[./-]\d{1,2}[./]\d{4}(?!\d)"
MONTHS = {
    "января": 1,
    "февраля": 2,
    "марта": 3,
    "апреля": 4,
    "мая": 5,
    "июня": 6,
    "июля": 7,
    "августа": 8,
    "сентября": 9,
    "октября": 10,
    "ноября": 11,
    "декабря": 12,
}
WRITTEN_DATE = r"(?<!\d)[«\"']?\d{1,2}[»\"']?\s+(?:" + "|".join(MONTHS) + r")\s+\d{4}(?!\d)"
ANY_DATE = rf"(?:{DATE}|{WRITTEN_DATE})"
WORD = r"[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?"
NAME = rf"{WORD}(?:\s*\({WORD}\))?\s+{WORD}\s+[А-ЯЁ][а-яё]*(?:вич[ау]?|вн[аыеу]|ич[ау]?|ичн[аыеу])"
NAME_RE = re.compile(NAME)
MONEY_RE = re.compile(
    r"(?<![\d.])(?P<rub>\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?:[,.](?P<fraction>\d{1,2}))?"
    r"\s*(?:руб(?:лей|ля|ль)?\.?|р\.)(?:\s*(?P<kop>\d{1,2})\s*коп(?:еек|ейки|ейка)?\.?)?",
    re.I,
)


def compact(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u00ad", "")).strip()


def parse_date(value: str) -> str | None:
    numeric = re.search(r"(?<!\d)(\d{1,2})[./-](\d{1,2})[./](\d{4})(?!\d)", value)
    written = re.search(r"(?<!\d)(\d{1,2})[»\"']?\s+(" + "|".join(MONTHS) + r")\s+(\d{4})(?!\d)", value, re.I)
    if numeric:
        day, month, year = map(int, numeric.groups())
    elif written:
        day, month, year = int(written[1]), MONTHS[written[2].lower()], int(written[3])
    else:
        return None
    try:
        if not 1900 <= year <= 2199:
            return None
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def money_value(match: re.Match) -> float | None:
    try:
        rubles = Decimal(re.sub(r"\s", "", match["rub"]))
        cents = match["kop"] or (match["fraction"] or "0").ljust(2, "0")
        return float(rubles + Decimal(cents) / 100)
    except InvalidOperation:
        return None


@lru_cache(maxsize=1)
def morphology():
    import pymorphy3

    return pymorphy3.MorphAnalyzer()


def normalize_name(source: str) -> str:
    """Normalize inflected Russian names using patronymic gender as a constraint.

    A surname can be invented in an anonymized corpus, so common surname endings
    are handled explicitly. A dictionary alone misreads many such surnames.
    """
    words = re.sub(r"\s*\([^)]*\)", "", source).split()
    if len(words) != 3:
        return source
    surname, first, patronymic = words
    female = bool(re.search(r"(?:вн|ичн)[аыеу]$", patronymic))
    gender = "femn" if female else "masc"
    if female:
        surname = re.sub(r"ской$", "ская", surname)
        surname = re.sub(r"(ов|ев|ин|ын)ой$", r"\1а", surname)
        surname = re.sub(r"ую$", "ая", surname)
        patronymic = re.sub(r"[ыеу]$", "а", patronymic)
    else:
        surname = re.sub(r"(ов|ев|ин|ын|цов|ников)[ау]$", r"\1", surname)
        surname = re.sub(r"ского$", "ский", surname)
        patronymic = re.sub(r"(вич|ич)[ау]$", r"\1", patronymic)
    candidates = [p for p in morphology().parse(first) if "Name" in p.tag and gender in p.tag]
    if candidates:
        inflected = candidates[0].inflect({"nomn"})
        if inflected:
            first = inflected.word.capitalize()
    return f"{surname} {first} {patronymic}"


def _reconcile_name(doc: CourtDocument, raw: str) -> str:
    normalized = normalize_name(raw)
    surname, *given = normalized.split()
    counts = Counter(normalize_name(m[0]) for m in NAME_RE.finditer(doc.text))
    for candidate, count in counts.most_common():
        other_surname, *other_given = candidate.split()
        if count < 2 or count <= counts[normalized] or given != other_given:
            continue
        if (
            abs(len(surname) - len(other_surname)) <= 1
            and SequenceMatcher(None, surname, other_surname).ratio() >= 0.88
        ):
            doc.issue(
                "name_ocr_variation",
                "Написание фамилии различается в повторяющихся блоках; выбрано наиболее часто встречающееся. Проверьте исходный акт.",
                "фио",
            )
            return candidate
    return normalized


class CourtDocument:
    def __init__(self, pages: list[PageText], filename: str):
        self.pages = pages
        self.texts = [compact(page.text) for page in pages]
        self.primary_texts = [primary_text(text) for text in self.texts]
        self.supplements = [
            text.split(SUPPLEMENT_MARKER, 1)[1].strip() for text in self.texts if SUPPLEMENT_MARKER in text
        ]
        self.text = "\n".join(self.primary_texts)
        self.result = ExtractionResult(pages=pages, fields={key: ExtractedField() for key in OCR_COLUMNS})
        self.put("Файл", filename, filename, method="metadata")

    def put(self, key: str, value, quote: str, confidence: float = 0.94, *, method: str = "rule"):
        if value is None or value == "":
            return
        normalized_quote = compact(quote)
        page = next((p.number for p, text in zip(self.pages, self.texts) if normalized_quote in text), None)
        if page is None and normalized_quote:
            # A snippet spanning pages is anchored at the page containing its beginning.
            page = next(
                (p.number for p, text in zip(self.pages, self.texts) if normalized_quote[:60] in text), None
            )
        self.result.fields[key] = ExtractedField(
            value=value,
            confidence=confidence,
            status="extracted" if confidence >= 0.8 else "uncertain",
            evidence=Evidence(page=page, quote=normalized_quote[:650], method=method),
        )

    def issue(self, code: str, message: str, field: str | None = None):
        issue = Issue(code=code, message=message, field=field)
        if issue not in self.result.issues:
            self.result.issues.append(issue)

    def put_date(self, key: str, match: re.Match | None, group: str | int = 1):
        if match:
            self.put(key, parse_date(match[group]), match[0])


def _classification(doc: CourtDocument) -> tuple[str, bool]:
    heading = doc.text[:1500].lower()
    writ_title = re.search(r"исполнительный\s+лист\b", heading)
    order_title = re.search(r"судебный\s+приказ\b", heading)
    legal_title = re.search(r"\b(?:определение|решение|постановление)\b", heading)
    main_titles = [match.start() for match in (writ_title, order_title) if match]
    if legal_title and (not main_titles or legal_title.start() < min(main_titles)):
        if re.search(r"суд|судь", heading):
            return "legal_act", False
    if writ_title:
        return "execution_writ", bool(re.search(r"выдан\s+органом|формат\s*:\s*http", doc.text, re.I))
    if re.search(r"исполнительный\s+лист\s+выдан", doc.text, re.I) and re.search(
        r"срок\s+предъявления\s+исполнительного", doc.text, re.I
    ):
        return "execution_writ", False
    if order_title:
        electronic = bool(re.search(r"электронн|должником\s+по\s+исполнительному", doc.text, re.I))
        return "court_order", electronic
    if re.search(r"определени[ея]|решени[ея]|постановлени[ея]", heading) and re.search(r"суд|судь", heading):
        return "legal_act", False
    return "unknown", False


def _case_candidates(text: str, header: str, kind: str) -> dict[str, tuple[str, str]]:
    candidates = {}
    patterns = [
        r"по\s+делу\s*(?:\([^)]*\))?\s*(?:№|N[eе]?)?\s*(?P<number>\d{1,3}\s*[-–]\s*\d+(?:-\d[\d ]*)?\s*/\s*\d{4})\s*(?:от|or)\s*(?P<date>"
        + ANY_DATE
        + ")",
        r"[Дд]ело\s*[№N]?\s*(?P<number>\d{1,3}\s*[-–]\s*\d+(?:-\d[\d ]*)?\s*/\s*\d{4})",
        r"(?P<number>\d{1,3}\s*[-–]\s*\d+(?:-\d[\d ]*)?\s*/\s*\d{4})",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            number = re.sub(r"\s", "", match["number"]).replace("–", "-")
            if 1900 <= int(number.rsplit("/", 1)[1]) <= 2199:
                candidates["дело_номер"] = (number, match[0])
            if "date" in match.groupdict() and (parsed := parse_date(match["date"])):
                candidates["дело_дата"] = (parsed, match[0])
            break
    if "дело_дата" not in candidates and not re.search(r"выдан\s+органом", text, re.I):
        # The heading of a printed act contains its date. Later dates on a writ form
        # describe issue/enforcement and must never fill the case-date column.
        heading_end = re.search(r"мировой\s+судья|Исполняющий|Гражданское|судья", header, re.I)
        heading = header[: heading_end.start()] if heading_end else header[:700]
        match = re.search(ANY_DATE, heading, re.I)
        if match and (parsed := parse_date(match[0])):
            candidates["дело_дата"] = (parsed, match[0])
    return candidates


def _case(doc: CourtDocument, kind: str):
    primary = _case_candidates(doc.text, doc.primary_texts[0] if doc.primary_texts else "", kind)
    for key, (value, quote) in primary.items():
        doc.put(key, value, quote)
    for supplement in doc.supplements:
        for key, (value, quote) in _case_candidates(supplement, supplement, kind).items():
            field = doc.result.fields[key]
            if field.value is None:
                doc.put(key, value, quote, 0.85, method="ocr_heading")
            elif field.value != value:
                field.status, field.confidence = "uncertain", min(field.confidence, 0.68)
                doc.issue(
                    "conflicting_ocr_heading",
                    "Повторное OCR заголовка даёт другой реквизит; сохранено первичное значение, требуется проверка.",
                    key,
                )


def _debtor_block(doc: CourtDocument) -> tuple[str, bool]:
    text = doc.text
    card = re.search(r"должником\s+по\s+исполнительному.{0,65}?физическое\s+лицо\s+", text, re.I | re.S)
    if card:
        tail = text[card.end() :]
        end = re.search(r"Орган\s*\(должностное|РЕШИЛ\s*\(|Сведения\s+о\s+взыскателе", tail, re.I)
        return tail[: end.start()] if end else tail[:2200], True
    cards = _printed_card_people(doc)
    if cards:
        if len(cards) > 1:
            doc.issue(
                "ambiguous_main_debtor",
                "В бланке несколько равноправных карточек должников. Основным временно выбран первый; сотруднику нужно подтвердить выбор.",
                "фио",
            )
        return cards[0], True
    for pattern in [r"[Дд]олжник\b\s*[:—-]?\s*", r"[Сс]ведения\s+о\s+должнике\s*[:—-]?\s*"]:
        matches = list(re.finditer(pattern, text))
        for match in reversed(matches):
            tail = text[match.end() : match.end() + 1800]
            if NAME_RE.search(tail[:450]):
                return tail, True
    operative = re.search(r"взыскать\s+(?:солидарно\s+)?с\s+", text, re.I)
    block = text[operative.end() :] if operative else text
    return re.split(r"в\s+пользу", block, flags=re.I)[0], False


def _personal(doc: CourtDocument, block: str, has_card: bool):
    match = NAME_RE.search(block)
    if not match:
        doc.issue("debtor_not_found", "Не удалось уверенно определить основного должника.", "фио")
        return
    name = _reconcile_name(doc, match[0])
    confidence = 0.97 if has_card else 0.86
    if any(issue.code in ("ambiguous_main_debtor", "name_ocr_variation") for issue in doc.result.issues):
        confidence = 0.68
    doc.put("фио", name, match[0], confidence)
    for key, value in zip(("фамилия", "имя", "отчетство"), name.split()):
        doc.put(key, value, match[0], confidence)
    identity = block[match.end() :]
    # Stop before the next person so missing DOB cannot be borrowed from a co-defendant.
    next_name = NAME_RE.search(identity)
    first_identity = identity[: next_name.start()] if next_name else identity
    birth = re.search(
        r"(?:род\.|pou\.|д\s*\.\s*р\.|дата\s+рождения)\s*[:—-]?\s*(" + ANY_DATE + ")", first_identity, re.I
    )
    if not birth:
        birth = re.search(r"(" + ANY_DATE + r")\s*(?:(?:года\s+)?рождения|г\.\s*р\.)", first_identity, re.I)
    doc.put_date("дата рождения", birth)
    for key, pattern in [
        ("инн", r"\bИНН\s*[:№]?\s*(\d[\d ]{9,15})"),
        ("снилс", r"СНИЛС\s*[:№]?\s*(\d{3}[- ]?\d{3}[- ]?\d{3}[- ]?\d{2})"),
        (
            "паспорт",
            r"паспорт(?:\s+гражданина\s+Российской\s+Федерации)?\s*[:№]?\s*(?:серия|серии)?\s*[:№]?\s*(\d{4})\s*(?:№\s*)?(\d{6})",
        ),
    ]:
        candidate = re.search(pattern, block, re.I)
        if not candidate and key == "паспорт":
            # Writ cards sometimes omit passport but the quoted judgment identifies this same person.
            for person in NAME_RE.finditer(doc.text):
                if normalize_name(person[0]) == name:
                    segment = doc.text[person.end() : person.end() + 260]
                    following = NAME_RE.search(segment)
                    if following:
                        segment = segment[: following.start()]
                    candidate = re.search(pattern, segment, re.I)
                    if candidate:
                        break
        if candidate:
            value = f"{candidate[1]} {candidate[2]}" if key == "паспорт" else re.sub(r"\D", "", candidate[1])
            if key == "инн" and len(value) not in (10, 12):
                doc.issue("invalid_identifier_length", "Распознанный ИНН имеет неполную длину.", key)
                continue
            doc.put(key, value, candidate[0], 0.96 if has_card else 0.88)
    card_inn = doc.result.fields["инн"].value
    if card_inn:
        for person in NAME_RE.finditer(doc.text):
            if normalize_name(person[0]) != name:
                continue
            segment = doc.text[person.end() : person.end() + 220]
            segment = re.split(r"[вB]\s+пользу", segment, flags=re.I)[0]
            next_person = NAME_RE.search(segment)
            if next_person:
                segment = segment[: next_person.start()]
            found = re.search(r"ИНН\s*(\d{10,12})", segment)
            if found and found[1] != card_inn:
                doc.issue(
                    "conflicting_identifier",
                    "ИНН в карточке должника и цитате судебного акта различаются; выбрано значение карточки.",
                    "инн",
                )
                doc.result.fields["инн"].status = "uncertain"
                doc.result.fields["инн"].confidence = 0.72
                break
    _address(doc, block)
    if doc.result.fields["улица"].value is None:
        for person in NAME_RE.finditer(doc.text):
            if normalize_name(person[0]) == name:
                tail = doc.text[person.end() : person.end() + 500]
                next_person = NAME_RE.search(tail)
                if next_person:
                    tail = tail[: next_person.start()]
                tail = re.split(r"в\s+пользу", tail, flags=re.I)[0]
                _address(doc, tail)
                if doc.result.fields["улица"].value is not None:
                    break
    if has_card and doc.result.fields["дата рождения"].value:
        for person in NAME_RE.finditer(_operative(doc)):
            if normalize_name(person[0]) != name:
                continue
            tail = _operative(doc)[person.end() : person.end() + 100]
            stated = re.search(ANY_DATE, tail)
            if stated and parse_date(stated[0]) != doc.result.fields["дата рождения"].value:
                doc.issue(
                    "conflicting_birth_date",
                    "Дата рождения в карточке и цитате акта различается; выбрана карточка.",
                    "дата рождения",
                )
                doc.result.fields["дата рождения"].status = "uncertain"
                break


def _printed_card_people(doc: CourtDocument) -> list[str]:
    """Find named birth/address cards on the reverse of printed writ forms."""
    for text in doc.primary_texts:
        if not re.search(r"[Пп][рР][оО][жЖ]\.|место работы", text):
            continue
        people = list(NAME_RE.finditer(text))
        cards = []
        for index, person in enumerate(people):
            end = people[index + 1].start() if index + 1 < len(people) else len(text)
            block = text[person.start() : end]
            if re.search(r"(?:" + DATE + r"\s*г\.\s*р\.|дата рождения неразборчива)", block[:150], re.I):
                cards.append(block)
        if cards:
            return cards
    return []


def _address(doc: CourtDocument, block: str):
    """Recognize ordinary addresses and the comma-delimited FSSP address form."""
    name = r"(?:(?:\d{1,2}-[йя]|\d{1,3}\s+лет)\s+)?[А-ЯЁ][А-Яа-яЁё -]{1,40}?"
    house = r"\d+(?:\s*[/]?\s*[А-Яа-яA-Za-z](?![А-Яа-яA-Za-z]))?(?:/\d+)?"
    street = re.search(
        rf"(?P<street>{name}\s+(?:ул\.?|улица|проспект|пр-т|пер\.?|переулок))"
        rf"\s*[,.;]*\s*[дД]\.?\s*(?P<house>{house})",
        block,
    )
    if not street:
        street = re.search(
            rf"(?P<prefix>ул(?:ица)?\.?\s*(?:пр\.)?|пр(?:оспект|-т)|пер(?:еулок)?\.?)\s*"
            rf"(?P<street>{name})\s*[,.;]+\s*(?:[дД]\.?\s*)?(?P<house>{house})",
            block,
        )
    if street:
        value = compact(street["street"]).strip(" .,;")
        prefix = street.groupdict().get("prefix")
        if prefix:
            value += " проспект" if "пр." in prefix else " ул." if prefix.startswith("ул") else f" {prefix}"
        elif re.search(r"\bул$", value):
            value += "."
        raw_house = re.sub(r"\s+", "", street["house"])
        # A letter suffix is the same house whether written '68 Б', '68Б' or '68/Б'.
        raw_house = re.sub(r"(?<=\d)([А-Яа-яA-Za-z])$", r"/\1", raw_house)
        raw_house = raw_house.translate(str.maketrans("ABCEHKMOPTXY", "АВСЕНКМОРТХУ"))
        doc.put("улица", value, street[0])
        doc.put("дом", raw_house, street[0])
        tail = block[street.end() : street.end() + 100]
        flat = re.search(
            r"(?:кв(?:артира)?\.?|квартира|xs\.)\s*[:№]?\s*([\d][\dА-Яа-яA-Za-z/. -]*)", tail, re.I
        )
        section = re.search(r"(?:сек\.?|с\.)\s*(\d+)\s*[,]?\s*(?:ком\.?|к\.)\s*(\d+)", tail, re.I)
        combined = re.match(r"\s*-\s*(\d+(?:[КK]\d+)?(?:/\d+)?)", tail)
        if section:
            section_label = "сек." if section[0].lower().startswith("сек") else "с."
            room_label = "ком." if "ком" in section[0].lower() else "к."
            doc.put(
                "кв",
                f"{section_label} {section[1]} {room_label} {section[2]}",
                street[0] + tail[: section.end()],
            )
        elif flat:
            value = re.split(r"\s+(?:г\.|пол\s|адрес|дата|род\.)", flat[1])[0].strip(" .")
            doc.put("кв", value, street[0] + tail[: flat.end()])
        elif combined:
            doc.put("кв", combined[1].replace("K", "К"), street[0] + tail[: combined.end()])
        return
    # Standard FSSP comma format ends with street, house, flat, after country and region.
    for address in re.finditer(r"адрес(?:\s+фактический)?\s*:\s*(.+?)(?=адрес|пол\s|$)", block, re.I):
        components = [item.strip(" .,„_;") for item in address[1].split(",")]
        components = [item for item in components if item]
        if len(components) < 4:
            continue
        street_name, house_value, flat_value = components[-3:]
        if not re.search(r"[А-Яа-яЁё]{3}", street_name) or not re.fullmatch(house, house_value):
            continue
        if not re.match(r"\d|сек", flat_value, re.I):
            continue
        street_name = street_name if re.search(r"ул\.|проспект|пер\.", street_name) else street_name + " ул."
        flat_value = re.sub(r"(\d)\s*к\.\s*(\d)", r"\1К\2", flat_value, flags=re.I)
        flat_value = re.sub(r"сек\s*(\d+)\s*(?:ком|к)\s*(\d+)", r"сек. \1 ком. \2", flat_value, flags=re.I)
        doc.put("улица", street_name, address[0], 0.86)
        doc.put("дом", house_value, address[0], 0.86)
        doc.put("кв", flat_value, address[0], 0.86)
        return


def _operative(doc: CourtDocument) -> str:
    precise = re.search(r"точная\s+.{0,45}?исполнения\s*:\s*", doc.text, re.I)
    if precise:
        return doc.text[precise.end() :]
    matches = list(re.finditer(r"взыскать\s+(?:солидарно\s+)?с\s+", doc.text, re.I))
    return doc.text[matches[0].start() :] if matches else doc.text


def _debt(doc: CourtDocument, operative: str):
    period = re.search(
        r"(?:за\s+период\s*|период\s*)(?:с\s*)?("
        + ANY_DATE
        + r")\s*(?:года|г\.)?\s*(?:по|до|[-–])\s*("
        + ANY_DATE
        + ")",
        operative,
        re.I,
    )
    if period:
        doc.put_date("период_дз_начало", period, 1)
        doc.put_date("период_дз_оконч", period, 2)
    # Match an amount only after the relevant liability label, before another liability.
    labels = {
        "дз_осн": r"задолженн\w*|основно[йг]\w*\s+долг\w*",
        "дз_пени": r"\bпени\b|\bпен[яю]\b",
        "дз_пошлина": r"государственн\w*\s+пошлин\w*|госпошлин\w*",
    }
    for field, label in labels.items():
        for match in re.finditer(label, operative, re.I):
            tail = operative[match.end() : match.end() + 500]
            next_label = re.search(r"\bпени\b|государственн\w*\s+пошлин\w*|почтов\w*\s+расход\w*", tail, re.I)
            if next_label:
                tail = tail[: next_label.start()]
            amount = MONEY_RE.search(tail)
            if amount:
                confidence = 0.94
                value = money_value(amount)
                # OCR may confuse 1 with ! in a grouped amount; surface the repair for review.
                if amount.start() > 0 and tail[amount.start() - 1] in "!I|" and " " in amount["rub"]:
                    value = float(
                        Decimal("1" + amount["rub"].replace(" ", "")) + Decimal(amount["kop"] or "0") / 100
                    )
                    confidence = 0.72
                    doc.issue(
                        "ocr_amount_repair",
                        "Символ перед суммой похож на ошибку OCR цифры 1; сумма требует проверки.",
                        field,
                    )
                doc.put(
                    field, value, operative[match.start() : match.end()] + tail[: amount.end()], confidence
                )
                break
            explicit = re.search(r"(?:в\s+размере|по)\s*(\d+(?:[,.]\d{1,2})?)(?![\d.])", tail)
            if explicit and field == "дз_пошлина":
                doc.put(
                    field,
                    float(explicit[1].replace(",", ".")),
                    operative[match.start() : match.end()] + tail[: explicit.end()],
                    0.76,
                )
                doc.issue(
                    "currency_not_recognized",
                    "Сумма пошлины распознана, обозначение валюты повреждено OCR.",
                    field,
                )
                break
    total = re.search(r"всего\s*(" + MONEY_RE.pattern + ")", operative, re.I)
    if total and all(doc.result.fields[key].value is not None for key in ("дз_осн", "дз_пени")):
        found_total = money_value(total)
        component_total = doc.result.fields["дз_осн"].value + doc.result.fields["дз_пени"].value
        if found_total is not None and abs(found_total - component_total) > 0.011:
            doc.issue(
                "debt_total_mismatch",
                "Основной долг и пени не совпадают с указанной итоговой суммой. Проверьте OCR и исходный акт.",
                "дз_осн",
            )
            doc.result.fields["дз_осн"].status = "uncertain"
    if re.search(r"судебные\s+расходы", operative, re.I) and doc.result.fields["дз_пошлина"].value is None:
        doc.issue(
            "unallocated_legal_costs",
            "Судебные расходы указаны без явной государственной пошлины; поле пошлины оставлено пустым.",
            "дз_пошлина",
        )


def _co_defendants(doc: CourtDocument, operative: str, kind: str):
    source = operative
    cards = _printed_card_people(doc) if kind == "execution_writ" else []
    if cards:
        names = [_reconcile_name(doc, NAME_RE.search(card)[0]) for card in cards]
        operative_matches = list(NAME_RE.finditer(re.split(r"в\s+пользу", operative, flags=re.I)[0]))
        # Prefer the complete court list if OCR dropped one of the card surnames.
        if len(operative_matches) > len(names):
            names = [m[0] for m in operative_matches]
        operative_names = [
            normalize_name(m[0]) for m in NAME_RE.finditer(re.split(r"в\s+пользу", operative, flags=re.I)[0])
        ]
        if set(map(normalize_name, names)) != set(operative_names):
            doc.issue(
                "conflicting_debtor_lists",
                "Состав должников в карточках отличается от резолютивной части. Перечень сформирован по карточкам; требуется проверка.",
                "соответчики_фио",
            )
        source = " ".join(cards)
    else:
        narrative = re.search(r"с\s+должников\s+(.{5,500}?)\s*[,]?\s*исследовав", doc.text, re.I)
        if narrative and kind == "court_order" and "выдан органом" in doc.text.lower():
            source = narrative[1]
        else:
            source = re.split(r"в\s+пользу", source, flags=re.I)[0]
            # The claim may list parties with no joint monetary award (for example state duty only).
            claim = re.search(
                r"гражданское\s+дело\s+по\s+иску.{0,180}?[кx]\s+(.{5,650}?)\s+[о9©]\s+взыскании",
                doc.text,
                re.I | re.S,
            )
            if claim and kind == "execution_writ":
                source = claim[1]
        names = [m[0] for m in NAME_RE.finditer(source)]
    unique = []
    seen = set()
    for name in names:
        identity = normalize_name(name)
        if identity not in seen:
            unique.append(name)
            seen.add(identity)
    if not unique and doc.result.fields["фио"].value:
        unique = [doc.result.fields["фио"].value]
    if unique:
        doc.put("соответчики_кол-во", len(unique), source[:600], 0.88)
        doc.put("соответчики_фио", ", ".join(unique), source[:600], 0.88)


def extract_court(pages: list[PageText], filename: str) -> ExtractionResult:
    """Extract one document. Filename is output metadata, never extraction input."""
    doc = CourtDocument(pages, filename)
    kind, electronic = _classification(doc)
    doc.result.document_type = kind
    if kind in ("legal_act", "unknown"):
        doc.result.table = "legal" if kind == "legal_act" else "unknown"
        if kind == "unknown":
            doc.issue("unknown_document_type", "Тип документа не определён; требуется проверка.")
        return doc.result
    doc.result.table = "ocr"
    label = "приказ" if kind == "court_order" else "ИЛ"
    doc.put("тип документа", label + (" эл" if electronic else ""), doc.text[:120])
    _case(doc, kind)
    block, has_card = _debtor_block(doc)
    _personal(doc, block, has_card)
    operative = _operative(doc)
    _debt(doc, operative)
    _co_defendants(doc, operative, kind)
    for key in ("фио", "дело_номер", "дело_дата", "дз_осн"):
        if doc.result.fields[key].value is None:
            doc.issue("missing_required_field", f"Не найдено обязательное поле «{key}».", key)
    return doc.result
