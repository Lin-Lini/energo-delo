"""Source-grounded FSSP XML and PDF extraction, independent of reference labels."""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from xml.etree.ElementTree import Element

from defusedxml import ElementTree

from app.domain import XML_COLUMNS, Evidence, ExtractedField, ExtractionResult, Issue, PageText

DOC_TYPES = {
    "O_IP_ACT_END_END": "Постановление об окончании ИП",
    "O_IP_ACT_END_STOP": "Постановление о прекращении ИП",
    "O_IP_ACT_REOPEN_CANCEL": "Постановление об отказе в возбуждении ИП",
    "O_IP_ACT_RETURN": "Постановление об окончании и возвращении ИД",
    "O_IP_RES_REOPEN": "Постановление о возбуждении",
}
DIRECT_FIELDS = {
    "DocType",
    "DebtorType",
    "DocDate",
    "IdDebtText",
    "IdDocNo",
    "IdDocDate",
    "IdDeloNo",
    "IdDeloDate",
    "IdDebtSum",
    "IpNo",
    "IdType",
    "DbtrAdr",
    "DbtrName",
}
DATE = r"\d{1,2}\.\d{1,2}\.\d{4,5}"
NUMBER = r"\d+(?:[\s\u00a0]\d{3})*(?:[.,]\d{1,2})?"
AMOUNT = re.compile(rf"(?P<amount>{NUMBER})\s*(?:руб(?:\.|лей|ля|ль)?|р\.)", re.IGNORECASE)
CATEGORIES = {
    "rub_deb": re.compile(r"задолженност\w*", re.IGNORECASE),
    "rub_peni": re.compile(r"\bпени\b|\bнеустойк\w*", re.IGNORECASE),
    "rub_poshlina": re.compile(r"государственн\w*\s+пошлин\w*|госпошлин\w*", re.IGNORECASE),
    "rub_post": re.compile(r"почтов\w*\s+(?:расход\w*|корреспонденц\w*)", re.IGNORECASE),
}


def _field(
    value, quote: str, locator: str | None = None, *, confidence=1.0, page=None, method="xml"
) -> ExtractedField:
    return ExtractedField(
        value=value,
        confidence=confidence,
        status="extracted",
        evidence=Evidence(
            quote=quote,
            locator=locator,
            page=page,
            method=method,
        ),
    )


def _number(value: str) -> float | None:
    try:
        number = Decimal(re.sub(r"\s+", "", value).replace(",", "."))
        if not number.is_finite() or abs(number) > Decimal("1e15"):
            return None
        return float(number)
    except InvalidOperation:
        return None


def _date(value: str) -> str | None:
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _namespace(tag: str) -> str:
    return tag.split("}", 1)[0] + "}" if tag.startswith("{") else ""


def _new_result(filename: str) -> ExtractionResult:
    result = ExtractionResult(
        document_type="fssp", table="xml", fields={key: ExtractedField() for key in XML_COLUMNS}
    )
    result.fields["FileName"] = _field(filename, filename, "filename", method="metadata")
    return result


def _debt_details(
    result: ExtractionResult, text: str, locator: str, method: str, page: int | None = None
) -> None:
    clean = re.sub(r"\s+", " ", text)
    category_hits = sorted(
        (match.start(), key, match)
        for key, pattern in CATEGORIES.items()
        for match in pattern.finditer(clean)
    )
    for index, (position, key, match) in enumerate(category_hits):
        next_position = category_hits[index + 1][0] if index + 1 < len(category_hits) else len(clean)
        clause = clean[match.end() : next_position]
        amount = AMOUNT.search(clause)
        if not amount:
            amount = re.search(
                rf"в\s+размере\s+(?P<amount>{NUMBER})\s*\([^)]*руб[^)]*\)", clause, re.IGNORECASE
            )
        if amount and amount.start() < 450:
            value = _number(amount.group("amount"))
            if result.fields[key].value is None:
                quote = clean[position : match.end() + amount.end()]
                result.fields[key] = _field(value, quote, locator, confidence=0.95, page=page, method=method)
            elif result.fields[key].value != value:
                result.fields[key].status = "uncertain"
                result.fields[key].confidence = 0.6
                if not any(issue.code == "multiple_claims" and issue.field == key for issue in result.issues):
                    result.issues.append(
                        Issue(
                            code="multiple_claims",
                            field=key,
                            message="В тексте несколько требований с разными суммами; сохранена первая сумма, требуется проверка объема взыскания.",
                        )
                    )
    # The principal period must not silently be replaced by a penalty period.
    principal = CATEGORIES["rub_deb"].search(clean)
    scope = clean[principal.end() :] if principal else clean
    next_category = re.search(r"\bпени\b|государственн\w*\s+пошлин", scope, re.IGNORECASE)
    if next_category:
        scope = scope[: next_category.start()]
    period = re.search(
        rf"(?:за\s+)?период\s*(?:с\s*)?(?P<start>{DATE})\s*(?:г\.?\s*)?(?:по|до|[-–—])\s*(?P<end>{DATE})",
        scope,
        re.IGNORECASE,
    )
    if period:
        for key, group in (("date_start", "start"), ("date_end", "end")):
            raw_date = period.group(group)
            value = _date(raw_date)
            if value:
                result.fields[key] = _field(
                    value, period.group(), locator, confidence=0.96, page=page, method=method
                )
            else:
                result.issues.append(
                    Issue(
                        code="invalid_date",
                        field=key,
                        message=f"Дата в источнике некорректна: {raw_date}. Значение не восстановлено догадкой.",
                    )
                )
    start, end = result.fields["date_start"].value, result.fields["date_end"].value
    if start and end and start > end:
        result.issues.append(
            Issue(
                code="reversed_period",
                field="date_start",
                message="Начало периода позже окончания; проверьте источник.",
            )
        )
        result.fields["date_start"].status = "uncertain"


def _house(raw: str, corpus: str = "") -> str:
    value = raw.strip()
    value = re.sub(r"(?<=\d)\s*[кК]\s*(?=\d)", " корп.", value)
    value = re.sub(r"(?<=\d)\s+([а-яА-Я])$", r"/\1", value)
    value = re.sub(r"(?<=\d)([а-яА-Я])$", r"/\1", value)
    if corpus:
        value += f" корп.{corpus}" if re.match(r"\d", corpus) else "/" + corpus
    return value


def _address_details(
    result: ExtractionResult, address: str, debt_text: str = "", *, method="xml", page=None
) -> None:
    parts = [part.strip() for part in address.split(",")]
    street = house = flat = city = ""
    if parts and parts[0] == "643" and len(parts) >= 9:
        city = parts[4] or parts[5]
        street, house, flat = parts[6:9]
        street_type = "ул."
        for suffix, canonical in (("пер", "пер."), ("пр-кт", "пр-кт"), ("городок", "городок.")):
            if re.search(re.escape(street) + rf"\s+{suffix}\b", debt_text, re.IGNORECASE) or re.search(
                rf"{suffix}\.?\s+" + re.escape(street), debt_text, re.IGNORECASE
            ):
                street_type = canonical
                break
        # Retain numeric ordinal placement from the source; labels can canonicalize
        # order for comparison, but extraction must not invent address semantics.
        street = f"{street_type} {street}" if street else ""
        house = _house(house)
    else:
        city_match = re.search(r"(?:^|,)\s*г\.?\s*([^,]+)", address, re.IGNORECASE)
        city = city_match.group(1).strip() if city_match else ""
        street_match = re.search(
            r"(?:^|,)\s*((?:ул\.?|пр-кт|пер\.?|городок\.?)\s+[^,]+|[^,]+?\s+(?:ул\.?|пр-кт|пер\.?))(?=,|$)",
            address,
            re.IGNORECASE,
        )
        if street_match:
            street = street_match.group(1).strip()
            street = re.sub(r"^(.+?)\s+(ул\.?|пр-кт|пер\.?)$", r"\2 \1", street)
        house_match = re.search(r"\bд\.?\s*([^,]+)", address, re.IGNORECASE)
        corpus_match = re.search(r"\bкорп\.?\s*([^,]+)", address, re.IGNORECASE)
        flat_match = re.search(r"\b(?:кв|квартира)\.?\s*([^,]+)", address, re.IGNORECASE)
        house = (
            _house(house_match.group(1), corpus_match.group(1) if corpus_match else "") if house_match else ""
        )
        flat = flat_match.group(1).strip() if flat_match else ""
    city = re.sub(r"^г\.?\s*", "", city)
    if street:
        street = (f"г {city}, " if city else "") + street
    for key, value in (("street", street), ("dom", house), ("kv", flat)):
        if value:
            result.fields[key] = _field(
                value,
                address,
                "/OIp/DbtrAdr" if method == "xml" else "DbtrAdr",
                confidence=0.9,
                method=method,
                page=page,
            )


def _validate(result: ExtractionResult) -> None:
    components = [result.fields[key].value for key in ("rub_deb", "rub_peni", "rub_poshlina", "rub_post")]
    total = result.fields["IdDebtSum"].value
    known_sum = sum(value for value in components if value is not None)
    if total is not None:
        if known_sum > total + 0.02 or (
            all(value is not None for value in components) and abs(known_sum - total) > 0.02
        ):
            result.issues.append(
                Issue(
                    code="amount_mismatch",
                    field="IdDebtSum",
                    message="Сумма компонентов не равна общей сумме в документе; требуется сверка.",
                )
            )
    if result.fields["DocType"].value not in DOC_TYPES:
        result.issues.append(
            Issue(
                code="unknown_fssp_subtype",
                field="DocType",
                message="Неизвестный подтип постановления ФССП; сохранен исходный код.",
            )
        )


def extract_fssp(xml_bytes: bytes, filename: str) -> ExtractionResult:
    """Read direct OIp children; nested enforcement records never override them."""
    root = ElementTree.fromstring(xml_bytes, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    if _local(root.tag) != "OIp":
        candidates = [node for node in root.iter() if _local(node.tag) == "OIp"]
        if len(candidates) != 1:
            raise ValueError("Ожидается один корневой документ ФССП OIp.")
        root = candidates[0]
    result = _new_result(filename)
    namespace = _namespace(root.tag)
    children: dict[str, list[Element]] = {}
    for node in root:
        if _namespace(node.tag) == namespace:
            children.setdefault(_local(node.tag), []).append(node)
    for key in DIRECT_FIELDS:
        nodes = children.get(key, [])
        if not nodes:
            continue
        values = [(node.text or "").strip() for node in nodes]
        raw = values[0]
        if not raw:
            continue
        value = _number(raw) if key == "IdDebtSum" else raw
        if value is None:
            result.issues.append(
                Issue(
                    code="invalid_amount",
                    field=key,
                    message="Сумма в XML не является допустимым конечным числом.",
                )
            )
            continue
        if key in {"DocDate", "IdDocDate", "IdDeloDate"}:
            value = _date(raw)
            if value is None:
                result.issues.append(
                    Issue(code="invalid_date", field=key, message=f"Некорректная дата: {raw}")
                )
                continue
        result.fields[key] = _field(value, raw, f"/OIp/{key}")
        if len(set(values)) > 1:
            result.fields[key].status = "uncertain"
            result.fields[key].confidence = 0.5
            result.issues.append(
                Issue(
                    code="duplicate_xml_field",
                    field=key,
                    message="Повторяющийся XML-элемент содержит разные значения.",
                )
            )
    code = result.fields["DocType"].value
    if code in DOC_TYPES:
        result.fields["DocType2"] = _field(DOC_TYPES[code], code, "/OIp/DocType", method="codebook")
    text = result.fields["IdDebtText"].value or ""
    _debt_details(result, text, "/OIp/IdDebtText", "xml")
    _address_details(result, result.fields["DbtrAdr"].value or "", text)
    _validate(result)
    result.pages = [
        PageText(
            number=1,
            text="\n".join(
                f"{_local(node.tag)}: {node.text.strip()}" for node in root if node.text and node.text.strip()
            ),
            method="xml",
        )
    ]
    return result


def extract_fssp_pdf(pages: list[PageText], filename: str) -> ExtractionResult:
    """Extract PDF independently; never locate or consult a paired XML document."""
    result = _new_result(filename)
    result.pages = pages
    clean_pages = [(page.number, re.sub(r"\s+", " ", page.text)) for page in pages]
    text = " ".join(content for _, content in clean_pages)

    def put(key: str, value, quote: str, confidence=0.91):
        page = next((number for number, content in clean_pages if quote in content), None)
        result.fields[key] = _field(value, quote, confidence=confidence, page=page, method="pdf-rule")

    patterns = {
        "DocType": r"Вид\s+документа:\s*(O_IP_[A-Z_]+)",
        "DocDate": rf"Постановление\s+(?:(?!Судебный\s+пристав).){{0,200}}?({DATE})",
        "IpNo": r"(?:Номер\s+ИП|производств[ао])\s*(?:№|:)\s*(\d+/\d+/\d+-ИП)",
        "IdDocNo": r"исполнительн\w*\s+документ\w*\s+(?:судебный\s+приказ|исполнительный\s+лист)\s*\(\d+\)\s*№\s*([A-ZА-Я0-9#/)–-]+(?:\s+(?=[0-9])[A-ZА-Я0-9#/)–-]+)*)(?=\s+от)",
        "IdDocDate": rf"исполнительн\w*\s+документ\w*\s+(?:судебный\s+приказ|исполнительный\s+лист)\s*\(\d+\)\s*№\s*[A-ZА-Я0-9#/)–\s-]+?\s+от\s+({DATE})",
        "IdType": r"исполнительн\w*\s+документ\w*\s+(?:судебный\s+приказ|исполнительный\s+лист)\s*\((\d+)\)",
        "IdDeloNo": r"по\s+делу\s*№\s*([^,\s]+)",
        "IdDeloDate": rf"вступившему\s+в\s+законную\s+силу\s+({DATE})",
        "DbtrName": r"в\s+отношении\s+должника\s*\(тип\s+должника:\s*[^)]+\):\s*([^,]+)",
        "DbtrAdr": r"адрес\s+должника:\s*(.+?),\s*в\s+пользу\s+взыскателя",
        "IdDebtText": rf"предмет\s+исполнения:\s*(.+?)\s+(?:всего\s+)?в\s+размере:\s*{NUMBER}\s*(?:р\.|руб)",
    }
    for key, pattern in patterns.items():
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            raw = match.group(1).strip()
            if key == "IdDocNo":
                raw = re.sub(r"\s+", "", raw)
            value = _date(raw) if key.endswith("Date") else raw
            if value is not None:
                put(key, value, match.group())
    debtor_type = re.search(r"тип\s+должника:\s*(физическое\s+лицо|юридическое\s+лицо)", text, re.IGNORECASE)
    if debtor_type:
        put(
            "DebtorType",
            "2" if debtor_type.group(1).lower().startswith("физ") else "1",
            debtor_type.group(),
            0.95,
        )
    total_matches = list(
        re.finditer(rf"(?:всего\s+)?в\s+размере:\s*({NUMBER})\s*(?:р\.|руб)", text, re.IGNORECASE)
    )
    if total_matches:
        operative_totals = [match for match in total_matches if match.group().lower().startswith("всего")]
        chosen = operative_totals[0] if operative_totals else total_matches[0]
        put("IdDebtSum", _number(chosen.group(1)), chosen.group())
        if len({_number(match.group(1)) for match in total_matches}) > 1:
            result.fields["IdDebtSum"].status = "uncertain"
            result.issues.append(
                Issue(
                    code="conflicting_pdf_amounts",
                    field="IdDebtSum",
                    message="В постановлении указаны разные общие суммы; выбрана сумма резолютивной части, требуется проверка.",
                )
            )
    code = result.fields["DocType"].value
    if code in DOC_TYPES:
        put("DocType2", DOC_TYPES[code], result.fields["DocType"].evidence.quote)
    debt_text = result.fields["IdDebtText"].value or ""
    debt_page = result.fields["IdDebtText"].evidence.page
    _debt_details(result, debt_text, "IdDebtText", "pdf-rule", debt_page)
    _address_details(
        result,
        result.fields["DbtrAdr"].value or "",
        debt_text,
        method="pdf-rule",
        page=result.fields["DbtrAdr"].evidence.page,
    )
    _validate(result)
    result.issues.append(
        Issue(
            code="pdf_fssp_source",
            severity="info",
            message="Постановление обработано по PDF; XML не использовался.",
        )
    )
    return result
