"""Document-scoped participants from explicit source contexts, never a global person registry."""

import hashlib
import json
import re
from pathlib import Path

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.domain import Evidence, ExtractedField, ExtractionResult, PageText
from app.extraction.court import (
    ANY_DATE,
    NAME_RE,
    REGION_MARKER,
    SUPPLEMENT_MARKER,
    CourtDocument,
    _address,
    compact,
    normalize_name,
    parse_date,
)
from app.store import RevisionConflict, now, summary
from app.validation import validate_result

VERSION = "participants/1"
ROLES = {
    "debtor": "Должник",
    "creditor": "Взыскатель",
    "claimant": "Истец",
    "respondent": "Ответчик",
    "applicant": "Заявитель",
    "third_party": "Третье лицо",
    "representative": "Представитель",
    "judge": "Судья",
    "bailiff": "Пристав",
    "unknown": "Роль не определена",
}
LABELS = {
    "name": "ФИО / наименование",
    "birth_date": "Дата рождения",
    "inn": "ИНН",
    "snils": "СНИЛС",
    "passport": "Паспорт",
    "ogrn": "ОГРН",
    "kpp": "КПП",
    "address": "Адрес",
}
IDENTITY = ("birth_date", "inn", "snils", "passport", "ogrn")
ROLE_RE = re.compile(
    r"(?P<debtor>должник\w*)|(?P<creditor>взыскател\w*)|(?P<claimant>ист(?:ец|ца|цу|цом))|"
    r"(?P<respondent>ответчик\w*)|(?P<applicant>заявител\w*)|(?P<third_party>треть\w*\s+лиц\w*)|"
    r"(?P<representative>представител\w*)|(?P<judge>судь[яи]|судья)|(?P<bailiff>пристав\w*)",
    re.I,
)
ORG_RE = re.compile(
    r"(?:(?:ОАО|ПАО|ООО|АО|ЗАО|МУП|ГУП|ПАО)\s*|[Аа]кционерн\w*\s+обществ\w*\s*)"
    r'(?:[«"“][^»"”\n]{1,160}[»"”]|[А-ЯЁ][а-яёА-ЯЁ\d-]*(?:\s+[А-ЯЁ][а-яёА-ЯЁ\d-]*){0,3})'
)
INITIALS_RE = re.compile(r"[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?\s+[А-ЯЁ]\.\s*[А-ЯЁ]\.")
ID_PATTERNS = {
    "inn": r"\bИНН\s*[:№]?\s*(?P<value>\d(?:[\d \t]|\n(?=\d)){8,18}\d)",
    "snils": r"СНИЛС\s*[:№]?\s*(?P<value>\d{3}[- \t]?\d{3}[- \t]?\d{3}[- \t]?\d{2})",
    "passport": r"паспорт(?:\s+гражданина\s+Российской\s+Федерации)?\s*[:№]?\s*(?:серия|серии)?\s*[:№]?\s*(?P<value>\d{4}\s*(?:№\s*)?\d{6})",
    "ogrn": r"ОГРН(?:ИП)?\s*[:№]?\s*(?P<value>\d{13,15})(?!\d)",
    "kpp": r"КПП\s*[:№]?\s*(?P<value>\d{9})(?!\d)",
}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def name_key(name):
    return compact(re.sub(r"[«»“”\"]", "", name)).casefold()


def span(page, start, end, locator=None):
    return {
        "page": page.number,
        "quote": page.text[start:end],
        "start": start,
        "end": end,
        "page_text_sha256": hashlib.sha256(page.text.encode()).hexdigest(),
        "method": "xml" if page.method == "xml" else "rule",
        "locator": locator,
    }


def fact(value, source, valid=True):
    return {"value": value, "status": "extracted" if valid else "uncertain", "evidence": source}


def primary(text):
    # Keep raw offsets, including leading whitespace. Supplemental OCR is not another person.
    return text[: min([text.find(m) for m in (REGION_MARKER, SUPPLEMENT_MARKER) if m in text] or [len(text)])]


def roles_for(text, start, end, kind, org=False):
    before = text[max(0, start - 240) : start]
    # Explicit collection clause, bounded by the creditor delimiter.
    for hit in re.finditer(
        r"взыскать\s+(?:солидарно\s+)?с\s+(?:должников\s*:?\s*)?(.{1,8000}?)\s+в\s+пользу", text, re.I | re.S
    ):
        if hit.start(1) <= start < hit.end(1):
            return "debtor", "Требование о взыскании"
    if re.search(r"в\s+пользу\s*$", before, re.I):
        return "creditor", "Требование о взыскании"
    if re.search(r"по\s+иску\s*$", before, re.I):
        return "claimant", "Описание дела"
    header = re.search(r"по\s+иску.{1,1500}?\sк\s+(.{1,2000}?)(?:\sо\s+взыскании|решил|$)", text, re.I | re.S)
    if header and header.start(1) <= start < header.end(1):
        return "respondent", "Описание дела"
    tail = text[end : end + 450]
    direct_creditor = re.search(r"взыскатель\s*[:—-]?\s*$", before, re.I)
    if kind == "execution_writ" and not org and not direct_creditor and re.search(r"должник", text, re.I):
        if re.search(
            rf"(?:{ANY_DATE})\s*г\.\s*р\.|дата\s+рождения\s+неразборчива", tail[:160], re.I
        ) and re.search(r"[Пп]рож|[Уу]рож|место\s+работы", tail, re.I):
            return "debtor", "Карточка должника"
    # Labelled electronic party block; stop at the next role or operative section.
    labels = list(ROLE_RE.finditer(before))
    if labels:
        label = labels[-1]
        tail = before[label.end() :]
        if (
            (not org or label.lastgroup not in {"judge", "bailiff"})
            and not NAME_RE.search(tail)
            and not ORG_RE.search(tail)
            and not re.search(r"РЕШИЛ|ПОСТАНОВИЛ|УСТАНОВИЛ", tail, re.I)
        ):
            return label.lastgroup, "Реквизиты участника"
    return "unknown", "Упоминание в документе"


def details(page, text, start, end):
    fields = {}
    part = text[start:end]
    birth = re.search(rf"(?:род\.|д\s*\.\s*р\.|дата\s+рождения)\s*[:—-]?\s*(?P<value>{ANY_DATE})", part, re.I)
    if not birth:
        birth = re.search(rf"(?P<value>{ANY_DATE})\s*(?:(?:года\s+)?рождения|г\.\s*р\.)", part, re.I)
    if birth:
        fields["birth_date"] = fact(
            parse_date(birth["value"]),
            span(page, start + birth.start("value"), start + birth.end("value")),
            bool(parse_date(birth["value"])),
        )
    else:
        unreadable = re.search(r"дата\s+рождения\s+неразборчива", part, re.I)
        if unreadable:
            fields["birth_date"] = fact(
                None, span(page, start + unreadable.start(), start + unreadable.end()), False
            )
    for key, pattern in ID_PATTERNS.items():
        match = re.search(pattern, part, re.I)
        if match:
            digits = re.sub(r"\D", "", match["value"])
            value = digits[:4] + " " + digits[4:] if key == "passport" else digits
            valid = (
                len(digits)
                in {"inn": (10, 12), "snils": (11,), "passport": (10,), "ogrn": (13, 15), "kpp": (9,)}[key]
            )
            fields[key] = fact(
                value, span(page, start + match.start("value"), start + match.end("value")), valid
            )
    address = re.search(
        r"(?:[Пп]рож\w*\s*\.?\s*[:.]|адрес(?:\s+должника)?\s*:)\s*(?P<value>[^\n]{3,300}(?:\n(?=\s*(?:кв\.|д\.|корп\.|г\.|ул\.))[^\n]{1,80})?)",
        part,
        re.I,
    )
    if address:
        raw = re.split(
            r",\s*(?:адрес|ИНН|ОГРН|пол\b|задолженност)", address["value"], maxsplit=1, flags=re.I
        )[0]
        fields["address"] = fact(
            compact(raw),
            span(page, start + address.start("value"), start + address.start("value") + len(raw)),
        )
    return fields


def xml_lines(page, allowed=None):
    found = list(
        re.finditer(
            r"^(?P<tag>[A-Za-z0-9_]+):[ \t]*(?P<value>.*?)(?=^[A-Za-z0-9_]+:|\Z)", page.text, re.M | re.S
        )
    )
    return [m for m in found if allowed is None or m["value"].strip() in allowed.get(m["tag"], [])]


def xml_records(page, allowed=None):
    lines = {}
    for m in xml_lines(page, allowed):
        lines.setdefault(m["tag"], []).append(m)
    mappings = {
        "DbtrName": (
            "debtor",
            {
                "inn": "DbtrInn",
                "snils": "IdDbtrSNILS",
                "birth_date": "idDbtrBorn",
                "ogrn": "IdDbtrOgrn",
                "address": "DbtrAdr",
            },
        ),
        "IdCrdrName": ("creditor", {"inn": "IdCrdrInn", "ogrn": "IdCrdrOgrn", "address": "IdCrdrAdr"}),
        "FioSign": ("bailiff", {}),
        "IpRisepristName": ("bailiff", {}),
        "Spi": ("bailiff", {}),
    }
    records = []
    for tag, (role, keys) in mappings.items():
        for match in lines.get(tag, []):
            if not match["value"].strip():
                continue
            source = span(page, match.start("value"), match.end("value"), "/OIp/" + tag)
            raw = match["value"].strip()
            name = normalize_name(raw) if NAME_RE.fullmatch(raw) else raw
            fields = {"name": fact(name, source)}
            ambiguous = len({m["value"].strip() for m in lines.get(tag, [])}) > 1
            for key, child in ({} if ambiguous else keys).items():
                values = lines.get(child, [])
                value_match = values[0] if len({v["value"].strip() for v in values}) == 1 else None
                if value_match and value_match["value"].strip():
                    value = value_match["value"].strip()
                    valid = True
                    if key == "birth_date":
                        from datetime import date

                        try:
                            value = date.fromisoformat(value).isoformat()
                        except ValueError:
                            valid = False
                    if key in {"inn", "snils", "ogrn"}:
                        valid = (
                            value.isdigit()
                            and len(value) in {"inn": (10, 12), "snils": (11,), "ogrn": (13, 15)}[key]
                        )
                    fields[key] = fact(
                        value,
                        span(page, value_match.start("value"), value_match.end("value"), "/OIp/" + child),
                        valid,
                    )
            records.append(
                {
                    "roles": [role],
                    "kind": "person" if NAME_RE.fullmatch(raw) else "organization",
                    "fields": fields,
                    "mentions": [{"context": "Реквизиты XML", "role": role, "source": source}],
                    "warnings": [
                        "В XML несколько записей этой роли; идентификаторы не распределены между ними автоматически."
                    ]
                    if ambiguous
                    else [],
                }
            )
    return records


def extract_participants(result, xml_values=None):
    records = []
    truncated = False
    for page in result.pages:
        text = primary(page.text)
        if page.method == "xml":
            records.extend(xml_records(page, xml_values))
        xml_scopes = xml_lines(page, xml_values) if page.method == "xml" else []
        matches = [(m, "person") for m in NAME_RE.finditer(text)] + [
            (m, "organization") for m in ORG_RE.finditer(text)
        ]
        matches += [
            (m, "person")
            for m in INITIALS_RE.finditer(text)
            if not any(a.start() <= m.start() < a.end() for a, _ in matches)
        ]
        matches.sort(key=lambda item: item[0].start())
        for index, (match, entity_kind) in enumerate(matches[:2000]):
            if page.method == "xml" and not any(
                m.start("value") <= match.start() < m.end("value") for m in xml_scopes
            ):
                continue
            # Structured XML lines already have scope-correct field mappings.
            if page.method == "xml":
                line_start = text.rfind("\n", 0, match.start()) + 1
                if re.match(
                    r"(?:DbtrName|IdCrdrName|FioSign|IpRisepristName|Spi):", text[line_start : match.start()]
                ):
                    continue
            role, context = roles_for(
                text, match.start(), match.end(), result.document_type, entity_kind == "organization"
            )
            # Initial-only names are kept only when an official's role is explicit.
            if (
                not NAME_RE.fullmatch(match[0])
                and entity_kind == "person"
                and role not in {"judge", "bailiff"}
            ):
                continue
            end = matches[index + 1][0].start() if index + 1 < len(matches) else len(text)
            if page.method == "xml":
                end = min(
                    end,
                    next(
                        m.end("value")
                        for m in xml_scopes
                        if m.start("value") <= match.start() < m.end("value")
                    ),
                )
            next_role = re.search(
                r"Взыскател\w*\s+по|Должник\w*\s+по|Орган\s*\(|РЕШИЛ|ПОСТАНОВИЛ|\bв\s+пользу",
                text[match.end() : end],
                re.I,
            )
            if next_role:
                end = match.end() + next_role.start()
            fields = details(page, text, match.end(), min(end, match.end() + 1800))
            fields["name"] = fact(
                normalize_name(compact(match[0]))
                if entity_kind == "person" and NAME_RE.fullmatch(match[0])
                else compact(match[0]),
                span(page, match.start(), match.end()),
            )
            records.append(
                {
                    "roles": [role],
                    "kind": entity_kind,
                    "fields": fields,
                    "mentions": [
                        {"context": context, "role": role, "source": span(page, match.start(), match.end())}
                    ],
                    "warnings": [],
                }
            )
        truncated |= len(matches) > 2000
    # Merge only compatible source records. Conflicting identifiers/DOB stay separate.
    groups = []
    for record in sorted(
        records,
        key=lambda r: (
            -(
                10 * sum(bool(r["fields"].get(k, {}).get("value")) for k in IDENTITY)
                + bool(r["fields"].get("address", {}).get("value"))
            )
        ),
    ):
        f = record["fields"]
        same = [
            g
            for g in groups
            if g["kind"] == record["kind"]
            and name_key(g["fields"]["name"]["value"]) == name_key(f["name"]["value"])
        ]
        compatible = []
        for other in same:
            o = other["fields"]
            common = [k for k in IDENTITY if f.get(k, {}).get("value") and o.get(k, {}).get("value")]
            if any(f[k]["value"] != o[k]["value"] for k in common):
                continue
            if (
                f.get("address", {}).get("value")
                and o.get("address", {}).get("value")
                and f["address"]["value"] != o["address"]["value"]
            ):
                continue
            if (
                not common
                and any(f.get(k, {}).get("value") for k in IDENTITY)
                and any(o.get(k, {}).get("value") for k in IDENTITY)
            ):
                continue
            role_overlap = bool(set(record["roles"]) & set(other["roles"]))
            roles = set(record["roles"] + other["roles"])
            party = roles <= {"debtor", "respondent", "unknown"} or roles <= {
                "creditor",
                "claimant",
                "applicant",
                "unknown",
            }
            if common or role_overlap or party:
                compatible.append(other)
        if len(compatible) > 1 and not any(f.get(k, {}).get("value") for k in IDENTITY):
            compatible = [
                g for g in compatible if not any(g["fields"].get(k, {}).get("value") for k in IDENTITY)
            ]
        if len(compatible) == 1:
            other = compatible[0]
            common = any(
                k in f and k in other["fields"] and f[k]["value"] == other["fields"][k]["value"]
                for k in IDENTITY
            )
            if common:
                for k, v in f.items():
                    other["fields"].setdefault(k, v)
            other["roles"] = list(dict.fromkeys(other["roles"] + record["roles"]))
            other["mentions"].extend(record["mentions"])
        else:
            groups.append(record)
    for record in groups:
        if len(record["roles"]) > 1 and "unknown" in record["roles"]:
            record["roles"].remove("unknown")
        name = record["fields"]["name"]["value"]
        if sum(g["fields"]["name"]["value"] == name for g in groups) > 1:
            record["warnings"].append(
                "Одноимённые записи не объединены: роли или идентифицирующие сведения различаются либо связь неоднозначна."
            )
        if any(f["status"] == "uncertain" for f in record["fields"].values()):
            record["warnings"].append(
                "Есть неразборчивые или некорректные реквизиты; они не переносятся в таблицу."
            )
        mentions = list({digest(m): m for m in record["mentions"]}.values())
        if len(mentions) > 100:
            record["warnings"].append("Показаны первые 100 упоминаний записи.")
            truncated = True
        record["mentions"] = mentions[:100]
        record["id"] = digest([VERSION, record["kind"], record["fields"]])[:32]
        record["selectable"] = "debtor" in record["roles"]
    groups.sort(key=lambda r: (not r["selectable"], r["roles"][0], r["fields"]["name"]["value"]))
    return groups[:200], truncated or len(groups) > 200


OCR_PROJECTION = {
    "фио": "name",
    "дата рождения": "birth_date",
    "инн": "inn",
    "снилс": "snils",
    "паспорт": "passport",
}


def projection(result, participant):
    fields = participant["fields"]
    mapping = OCR_PROJECTION if result.table == "ocr" else {"DbtrName": "name", "DbtrAdr": "address"}
    projected = {}
    for target, source_key in mapping.items():
        if target not in result.fields:
            continue
        value = fields.get(source_key)
        if value and value["status"] != "uncertain" and value["value"] is not None:
            evidence = Evidence.model_validate(value["evidence"])
            evidence.method = "human_selection"
            projected[target] = ExtractedField(
                value=value["value"], status="corrected", confidence=1, evidence=evidence
            )
        else:
            projected[target] = ExtractedField(evidence=Evidence(method="human_selection"))
    if result.table == "ocr":
        parts = str(fields["name"]["value"]).split()
        for key, value in zip(
            ("фамилия", "имя", "отчетство"),
            parts if participant["kind"] == "person" and len(parts) == 3 else (None, None, None),
        ):
            if key in result.fields:
                projected[key] = (
                    projected["фио"].model_copy(update={"value": value})
                    if value
                    else ExtractedField(evidence=Evidence(method="human_selection"))
                )
    address = fields.get("address")
    parsed = (
        CourtDocument([PageText(number=1, text=address["value"])], "")
        if address and address["value"]
        else None
    )
    if parsed:
        _address(parsed, address["value"])
    for source_key, target in zip(
        ("улица", "дом", "кв"), ("улица", "дом", "кв") if result.table == "ocr" else ("street", "dom", "kv")
    ):
        if target not in result.fields:
            continue
        value = parsed.result.fields[source_key].value if parsed else None
        projected[target] = ExtractedField(
            value=value,
            status="corrected" if value else "missing",
            confidence=1 if value else 0,
            evidence=Evidence(
                **(
                    {
                        "page": address["evidence"]["page"],
                        "quote": address["evidence"]["quote"],
                        "method": "human_selection",
                    }
                    if value
                    else {"method": "human_selection"}
                )
            ),
        )
    return projected


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0, le=9223372036854775807)
    participant_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    confirmed: bool = False
    replace_corrected: bool = False


class ParticipantService:
    def __init__(self, store):
        self.store = store
        with store.connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS document_participant_selections (document_id TEXT PRIMARY KEY, participant_id TEXT NOT NULL, parser_version TEXT NOT NULL, applied_revision INTEGER NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL, projection_json TEXT NOT NULL)"
            )

    def row(self, doc_id):
        row = self.store.get(doc_id)
        if not row:
            raise HTTPException(404, "Документ не найден")
        if not row["result"] or row["status"] not in {"ready", "review"}:
            raise HTTPException(409, "Сначала завершите обработку документа")
        return row

    @staticmethod
    def participants(row, result):
        values = None
        if any(p.method == "xml" for p in result.pages):
            try:
                path = Path(row["path"])
                if path.stat().st_size > 32 * 1024 * 1024:
                    raise ValueError
                raw = path.read_bytes()
                if hashlib.sha256(raw).hexdigest() != row["sha256"]:
                    raise ValueError
                root = ElementTree.fromstring(
                    raw, forbid_dtd=True, forbid_entities=True, forbid_external=True
                )
                if root.tag.rsplit("}", 1)[-1] != "OIp":
                    roots = [e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == "OIp"]
                    if len(roots) != 1:
                        raise ValueError
                    root = roots[0]
                namespace = root.tag.split("}")[0] if "}" in root.tag else ""
                values = {}
                for node in root:
                    ns = node.tag.split("}")[0] if "}" in node.tag else ""
                    if ns == namespace and node.text and node.text.strip():
                        values.setdefault(node.tag.rsplit("}", 1)[-1], []).append(node.text.strip())
            except (OSError, ValueError, ElementTree.ParseError, DefusedXmlException) as exc:
                raise HTTPException(
                    409, "Не удалось проверить исходный XML для карточек участников."
                ) from exc
        return extract_participants(result, values)

    def listing(self, doc_id, role):
        row = self.row(doc_id)
        result = ExtractionResult.model_validate(row["result"])
        items, truncated = self.participants(row, result)
        with self.store.connect() as db:
            selected = db.execute(
                "SELECT * FROM document_participant_selections WHERE document_id=?", (doc_id,)
            ).fetchone()
        selection = dict(selected) if selected else None
        if selection:
            expected = json.loads(selection.pop("projection_json"))
            selection["current"] = (
                selection["parser_version"] == VERSION
                and any(p["id"] == selection["participant_id"] for p in items)
                and all(
                    result.fields.get(k) and result.fields[k].model_dump(mode="json") == v
                    for k, v in expected.items()
                )
            )
        return {
            "revision": row["revision"],
            "version": VERSION,
            "items": items,
            "selection": selection,
            "truncated": truncated,
            "roles": ROLES,
            "labels": LABELS,
            "can_select": role in {"operator", "admin"} and result.table in {"ocr", "xml"},
        }

    def prepare(self, doc_id, payload):
        row = self.row(doc_id)
        if row["revision"] != payload.revision:
            raise HTTPException(409, "Документ изменён. Обновите карточки участников и повторите выбор.")
        result = ExtractionResult.model_validate(row["result"])
        participants, _ = self.participants(row, result)
        chosen = next((p for p in participants if p["id"] == payload.participant_id), None)
        if not chosen or not chosen["selectable"] or result.table not in {"ocr", "xml"}:
            raise HTTPException(422, "Выберите запись с явной ролью должника в этом документе.")
        updated = projection(result, chosen)
        changes = {k: {"before": result.fields[k].model_dump(), "after": v.value} for k, v in updated.items()}
        corrected = [
            k
            for k in updated
            if result.fields[k].status == "corrected" or result.fields[k].evidence.method == "human"
        ]
        result.fields.update(updated)
        result.issues = [
            i
            for i in result.issues
            if i.code not in {"ambiguous_main_debtor", "debtor_not_found", "uncertain_fields"}
        ]
        validate_result(result)
        result.issues = list({(i.code, i.field, i.message): i for i in result.issues}.values())
        return row, result, chosen, changes, corrected

    def preview(self, doc_id, payload):
        row, _, chosen, changes, corrected = self.prepare(doc_id, payload)
        return {
            "revision": row["revision"],
            "participant_id": chosen["id"],
            "changes": changes,
            "corrected_fields": corrected,
        }

    def select(self, doc_id, payload, actor):
        if not payload.confirmed:
            raise HTTPException(422, "Подтвердите перенос реквизитов выбранного должника.")
        row, result, chosen, changes, corrected = self.prepare(doc_id, payload)
        if corrected and not payload.replace_corrected:
            raise HTTPException(409, "В таблице есть ручные правки. Подтвердите их замену отдельно.")
        selected_fields = {k: result.fields[k].model_dump(mode="json") for k in changes}
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            saved = db.execute(
                "UPDATE documents SET result=?,reviewed=0,status='review',summary_json=?,revision=revision+1 WHERE id=? AND revision=?",
                (
                    result.model_dump_json(),
                    json.dumps(summary(result.model_dump())),
                    doc_id,
                    payload.revision,
                ),
            )
            if saved.rowcount != 1:
                raise RevisionConflict
            db.execute(
                "INSERT OR REPLACE INTO document_participant_selections VALUES (?,?,?,?,?,?,?)",
                (
                    doc_id,
                    chosen["id"],
                    VERSION,
                    payload.revision + 1,
                    actor,
                    now(),
                    json.dumps(selected_fields, ensure_ascii=False),
                ),
            )
            db.execute(
                "INSERT INTO audit(document_id,created_at,action,payload) VALUES(?,?,?,?)",
                (
                    doc_id,
                    now(),
                    "participant_selected",
                    json.dumps(
                        changes
                        | {
                            "_participant": {
                                "id": chosen["id"],
                                "name": chosen["fields"]["name"]["value"],
                                "actor": actor,
                            }
                        },
                        ensure_ascii=False,
                    ),
                ),
            )
        return {"revision": payload.revision + 1, "participant_id": chosen["id"]}


def participant_router(store):
    service = ParticipantService(store)
    router = APIRouter(prefix="/api/documents")

    @router.get("/{doc_id}/participants")
    def listing(doc_id: str, request: Request):
        return service.listing(doc_id, request.state.role)

    @router.post("/{doc_id}/participants/preview")
    def preview(doc_id: str, payload: Selection):
        return service.preview(doc_id, payload)

    @router.put("/{doc_id}/participants/selection")
    def select(doc_id: str, payload: Selection, request: Request):
        try:
            return service.select(doc_id, payload, request.state.actor)
        except RevisionConflict:
            raise HTTPException(
                409, "Документ изменён другим сотрудником. Обновите карточки участников."
            ) from None

    return router
