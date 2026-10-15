"""Bounded, field-specific OCR recovery; no labels, filenames or debt arithmetic.

Two page-region observations establish context. A missing/disagreeing observation
cannot be settled by a majority vote; a single candidate needs two agreeing close
reads. Agreement is a conservative gate, not independent ground truth.
"""

import hashlib
import json
import os
import re
import shutil
from decimal import Decimal
from pathlib import Path
from statistics import median

import pymupdf
import pytesseract
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from app.domain import Evidence, ExtractedField, PageText, SourceWord
from app.extraction.court import (
    ANY_DATE,
    REGION_MARKER,
    CourtDocument,
    _case_candidates,
    _debt,
    compact,
    parse_date,
    primary_text,
)
from app.pdf_reader import ocr_data, serialized_pdf
from app.review_policy import EXPENSE_LABELS, expense_amounts

VERSION = "field-ocr/2"
CASE_NUMBER = r"(?<!\d)\d{1,3}\s*[-–]\s*\d+(?:-\d[\d ]*)?\s*/\s*\d{4}(?!\d)"


class Reading(BaseModel):
    page: PageText
    scores: list[float] = Field(default_factory=list)


def reflow(text, words, scores):
    """Restore row order in a small single-column region, preserving every box."""
    if not words or len(words) != len(scores):
        return Reading(page=PageText(number=1, text=text, method="ocr", words=words))
    tolerance = median(w.box[3] - w.box[1] for w in words) * 0.65
    rows = []
    for word, score in sorted(zip(words, scores), key=lambda pair: sum(pair[0].box[1::2]) / 2):
        center = (word.box[1] + word.box[3]) / 2
        if not rows or abs(center - rows[-1][0]) > tolerance:
            rows.append((center, []))
        rows[-1][1].append((word, score))
    chunks, placed, ordered_scores, length = [], [], [], 0
    for _, row in rows:
        for index, (word, score) in enumerate(sorted(row, key=lambda pair: pair[0].box[0])):
            token = text[word.start : word.end]
            separator = ("\n" if index == 0 else " ") if chunks else ""
            start = length + len(separator)
            chunks.append(separator + token)
            length = start + len(token)
            placed.append(SourceWord(start=start, end=length, box=word.box))
            ordered_scores.append(score)
    return Reading(
        page=PageText(number=1, text="".join(chunks), method="ocr", words=placed), scores=ordered_scores
    )


@serialized_pdf
def read_region(path, page_number, box, dpi, psm, cache_dir=None):
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    key = [VERSION, str(pytesseract.get_tesseract_version()), digest, page_number, box, dpi, psm]
    cache = (
        Path(cache_dir) / "field-ocr" / (hashlib.sha256(json.dumps(key).encode()).hexdigest() + ".json")
        if cache_dir
        else None
    )
    if cache and cache.exists():
        try:
            return Reading.model_validate_json(cache.read_text())
        except (ValueError, TypeError):
            pass
    with pymupdf.open(path) as pdf:
        page = pdf[page_number - 1]
        if page.rect.width * page.rect.height * (dpi / 72) ** 2 > 50_000_000:
            raise ValueError("Слишком большой растр страницы для повторного OCR")
        # A clipped PDF render can shift overlaid text by a subpixel. Crop the
        # displayed raster so region reads use the same pixels as the original.
        pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
        full = Image.frombytes("L", (pix.width, pix.height), pix.samples)
        left, top, right, bottom = (round(v * size) for v, size in zip(box, (full.width, full.height) * 2))
        image = full.crop((left, top, right, bottom))
        border = 12 if psm == 7 else 0
        padded = ImageOps.expand(image, border=border, fill=255)
        text, words, scores = ocr_data(padded, psm, padded.width, padded.height, timeout=20)
        translated = []
        for w in words:
            b = w.box
            x0 = (left + b[0] * padded.width - border) / full.width
            y0 = (top + b[1] * padded.height - border) / full.height
            x1 = (left + b[2] * padded.width - border) / full.width
            y1 = (top + b[3] * padded.height - border) / full.height
            translated.append(
                w.model_copy(update={"box": tuple(round(max(0, min(1, v)), 7) for v in (x0, y0, x1, y1))})
            )
        reading = (
            reflow(text, translated, scores)
            if psm == 11
            else Reading(
                page=PageText(number=page_number, text=text, method="ocr", words=translated), scores=scores
            )
        )
        reading.page.number = page_number
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        temporary = cache.with_suffix(f".{os.getpid()}.tmp")
        temporary.write_text(reading.model_dump_json())
        temporary.replace(cache)
    return reading


def matched_words(reading, start, end):
    return [
        (w, score) for w, score in zip(reading.page.words, reading.scores) if w.start < end and w.end > start
    ]


def candidates(reading, target, electronic):
    text = compact(reading.page.text)
    if target == "case":
        if electronic and not re.search(r"по\s+делу", text, re.I):
            return {}
        if not electronic and not re.search(r"дело\s*(?:№|Ne|N)", text, re.I):
            return {}
        values = _case_candidates(text, text, "execution_writ")
        # An electronic form's issue/effective date is never the date of its act.
        if electronic:
            dated = re.search(
                r"по\s+делу.{0,140}?" + CASE_NUMBER + r"\s*(?:от|or)\s*(" + ANY_DATE + r")", text, re.I
            )
            if not dated:
                values.pop("дело_дата", None)
        return values
    doc = CourtDocument([reading.page], "region.pdf")
    _debt(doc, text)
    field = doc.result.fields["дз_пошлина"]
    if field.value is None or field.status != "extracted" or doc.result.issues:
        return {}
    if re.search(r"не\s+(?:взыск|подлеж)|отказ|возврат|ранее|образец|пример", text, re.I):
        return {}
    if re.search(r"(?<!\d)[-−]\s*\d", text):
        return {}
    if expense_amounts(EXPENSE_LABELS["дз_пошлина"], text) != {Decimal(str(field.value))}:
        return {}
    return {"дз_пошлина": (field.value, field.evidence.quote)}


def value_span(reading, key, value):
    pattern = (
        ANY_DATE
        if key == "дело_дата"
        else CASE_NUMBER
        if key == "дело_номер"
        else r"\d+(?:[ \u00a0]\d{3})*(?:[,.]\d{1,2})?"
    )
    for match in re.finditer(pattern, reading.page.text, re.I):
        raw = match[0]
        parsed = (
            parse_date(raw)
            if key == "дело_дата"
            else re.sub(r"\s", "", raw).replace("–", "-")
            if key == "дело_номер"
            else float(raw.replace(" ", "").replace("\u00a0", "").replace(",", "."))
        )
        if parsed == value:
            return match.span()
    return None


def quality(reading, key, value):
    span = value_span(reading, key, value)
    words = matched_words(reading, *span) if span else []
    return sum(s for _, s in words) / len(words) if words else 0


def region_box(page, target):
    text = primary_text(page.text)
    matches = list(
        re.finditer(
            r"по\s+делу|дело\s*(?:№|Ne|N)" if target == "case" else EXPENSE_LABELS["дз_пошлина"], text, re.I
        )
    )
    if not matches:
        return None
    anchor = matches[0] if target == "case" else matches[-1]
    words = [w for w in page.words if w.start < anchor.end() and w.end > anchor.start()]
    if not words:
        return None
    y0, y1 = min(w.box[1] for w in words), max(w.box[3] for w in words)
    if target == "case" and y0 > 0.42:
        return None
    electronic = "по" in anchor[0].casefold()
    before, after = ((0.035, 0.05) if electronic else (0.025, 0.012)) if target == "case" else (0.003, 0.024)
    return (0, max(0, y0 - before), 1, min(1, y1 + after))


def close_box(reading, key, value):
    span = value_span(reading, key, value)
    words = matched_words(reading, *span) if span else []
    if not words:
        return None
    boxes = [w.box for w, _ in words]
    return (
        max(0, min(b[0] for b in boxes) - 0.006),
        max(0, min(b[1] for b in boxes) - 0.004),
        min(1, max(b[2] for b in boxes) + 0.006),
        min(1, max(b[3] for b in boxes) + 0.004),
    )


def resolve(readings, key, target, electronic, zoom):
    observed = [(r, candidates(r, target, electronic).get(key)) for r in readings]
    populated = [(r, v) for r, v in observed if v is not None]
    values = {v[0] for _, v in populated}
    if len(values) != 1:
        return None
    value = next(iter(values))
    valid = [(r, v) for r, v in populated if quality(r, key, value) >= 0.6]
    if not valid:
        return None
    confidence = min(quality(r, key, value) for r, _ in valid)
    if len(valid) < 2 or confidence < 0.8:
        source, _ = valid[0]
        box = close_box(source, key, value)
        if not box:
            return None
        # Both close reads must contain exactly this value; never construct digits.
        close_scores = []
        for dpi in (300, 400):
            close = zoom(box, dpi)
            span = value_span(close, key, value)
            if not span or quality(close, key, value) < 0.8:
                return None
            close_scores.append(quality(close, key, value))
            pattern = (
                ANY_DATE
                if key == "дело_дата"
                else CASE_NUMBER
                if key == "дело_номер"
                else r"\d+(?:[ \u00a0]\d{3})*(?:[,.]\d{1,2})?"
            )
            if len(re.findall(pattern, close.page.text, re.I)) != 1:
                return None
        confidence = min(close_scores)
    return *valid[0], confidence


def append_reading(page, reading):
    separator = "\n\n" + REGION_MARKER + "\n"
    offset = len(page.text) + len(separator)
    page.text += separator + reading.page.text
    page.words.extend(
        w.model_copy(update={"start": w.start + offset, "end": w.end + offset}) for w in reading.page.words
    )


def refine_court(path, result, cache_dir=None, *, reader=read_region):
    if result.document_type not in {"court_order", "execution_writ"} or not result.pages:
        return result
    fields = result.fields
    missing = {k for k in ("дело_номер", "дело_дата") if fields[k].value is None}
    fee = any(
        i.code in {"currency_not_recognized", "ocr_amount_repair"} and i.field == "дз_пошлина"
        for i in result.issues
    )
    if not (missing or fee) or not shutil.which("tesseract"):
        return result
    electronic = bool(re.search(r"выдан\s+органом", primary_text(result.pages[0].text), re.I))
    for target, keys in (("case", missing), ("fee", {"дз_пошлина"} if fee else set())):
        page = (
            next((p for p in result.pages if p.number == fields["дз_пошлина"].evidence.page), result.pages[0])
            if target == "fee"
            else result.pages[0]
        )
        box = region_box(page, target) if keys else None
        if not box:
            continue
        try:
            readings = [
                reader(path, page.number, box, dpi, psm, cache_dir)
                for dpi, psm in ((300, 6), (400, 6), (400, 11))
            ]
            if (
                target == "case"
                and electronic
                and any(
                    sum(bool(candidates(r, target, electronic).get(k)) for r in readings) < 2 for k in keys
                )
            ):
                tight = (box[0], min(box[3], box[1] + 0.032), box[2], max(box[1], box[3] - 0.026))
                if tight[1] < tight[3]:
                    readings.append(reader(path, page.number, tight, 400, 11, cache_dir))
            known_case = fields["дело_номер"].value
            if (
                target == "case"
                and known_case
                and any(
                    (candidate := candidates(r, target, electronic).get("дело_номер"))
                    and candidate[0] != known_case
                    for r in readings
                )
            ):
                continue
            appended = set()
            for key in sorted(keys):
                if fields[key].status == "corrected" or fields[key].evidence.method == "human":
                    continue
                resolved = resolve(
                    readings,
                    key,
                    target,
                    electronic,
                    lambda b, d: reader(path, page.number, b, d, 7, cache_dir),
                )
                if not resolved:
                    continue
                reading, (value, quote), confidence = resolved
                if key == "дз_пошлина" and fields[key].value != value:
                    continue
                if key in {"дело_дата", "дело_номер"}:
                    start, end = value_span(reading, key, value)
                    quote = reading.page.text[start:end]
                if id(reading) not in appended:
                    append_reading(page, reading)
                    appended.add(id(reading))
                fields[key] = ExtractedField(
                    value=value,
                    confidence=min(0.94, confidence),
                    status="extracted",
                    evidence=Evidence(page=page.number, quote=quote, method="ocr_region_consensus"),
                )
                result.issues = [
                    i
                    for i in result.issues
                    if not (
                        i.field == key
                        and i.code
                        in {"missing_required_field", "currency_not_recognized", "ocr_amount_repair"}
                    )
                ]
        except (RuntimeError, ValueError, OSError):
            # Optional recovery must not turn a readable document into a failed job.
            continue
    return result
