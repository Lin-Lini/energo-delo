"""Page-wise text-layer/OCR routing with a content-addressed local cache."""

import hashlib
import json
import os
import re
import shutil
import threading
from functools import wraps
from pathlib import Path

import pymupdf
import pytesseract
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field

from app.domain import PageText, SourceWord

CACHE_VERSION = "pdf-v6-word-geometry"
MAX_PAGES = 150
os.environ.setdefault("OMP_THREAD_LIMIT", "1")
PDF_LOCK = threading.RLock()


class OcrOptions(BaseModel):
    """Explicit experimental controls; omitted options preserve the production reader."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    dpi: int = Field(default=300, ge=150, le=400)
    psm: int = Field(default=3, ge=3, le=6)
    repeat_heading: bool = True
    autocontrast: bool = False


def ocr_cache_path(path: Path, cache_dir: Path | None, force_ocr: bool, options=None):
    if cache_dir is None:
        return None
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    suffix = "-forced" if force_ocr else ""
    if options is not None:
        # The research caller additionally namespaces by engine/traineddata fingerprint.
        fingerprint = hashlib.sha256(options.model_dump_json().encode()).hexdigest()[:20]
        suffix += "-options-" + fingerprint
    return cache_dir / f"{digest}-{CACHE_VERSION}{suffix}.json"


def serialized_pdf(function):
    """MuPDF is not thread-safe; API previews and the worker share this lock."""

    @wraps(function)
    def wrapped(*args, **kwargs):
        with PDF_LOCK:
            return function(*args, **kwargs)

    return wrapped


@serialized_pdf
def read_pdf(
    path: Path, cache_dir: Path | None = None, force_ocr: bool = False, *, options: OcrOptions | None = None
) -> list[PageText]:
    cache_path = ocr_cache_path(path, cache_dir, force_ocr, options)
    selected = options or OcrOptions()
    if cache_path and cache_path.exists():
        try:
            return [PageText.model_validate(p) for p in json.loads(cache_path.read_text())]
        except (ValueError, TypeError):
            pass
    pages = []
    with pymupdf.open(path) as pdf:
        if pdf.needs_pass:
            raise ValueError("PDF защищён паролем. Загрузите доступную для чтения копию.")
        if len(pdf) > MAX_PAGES:
            raise ValueError(f"В одном файле допускается не более {MAX_PAGES} страниц.")
        for i, page in enumerate(pdf):
            sort = "O_IP_" in pdf[0].get_text() or "судебных приставов" in pdf[0].get_text().casefold()
            pages.append(read_page(page, i + 1, selected, force_ocr=force_ocr, sort=sort))
    if cache_path:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        temp = cache_path.with_suffix(f".{os.getpid()}.tmp")
        temp.write_text(json.dumps([p.model_dump() for p in pages], ensure_ascii=False), encoding="utf-8")
        temp.replace(cache_path)
    return pages


def normalized_box(rect, width, height):
    values = (rect[0] / width, rect[1] / height, rect[2] / width, rect[3] / height)
    return tuple(round(max(0.0, min(1.0, value)), 7) for value in values)


def native_words(page, text: str, sort: bool) -> list[SourceWord]:
    words, cursor = [], 0
    for x0, y0, x1, y1, word, *_ in page.get_text("words", sort=sort):
        start = text.find(word, cursor)
        if start < 0:
            continue
        cursor = start + len(word)
        rect = pymupdf.Rect(x0, y0, x1, y1) * page.rotation_matrix
        box = normalized_box(rect, page.rect.width, page.rect.height)
        if box[0] < box[2] and box[1] < box[3]:
            words.append(SourceWord(start=start, end=cursor, box=box))
    return words


def ocr_data(image, psm: int, width: int, height: int, *, timeout=90):
    data = pytesseract.image_to_data(
        image,
        lang="rus+eng",
        config=f"--psm {psm}",
        output_type=pytesseract.Output.DICT,
        timeout=timeout,
    )
    chunks, words, confidences, previous, length = [], [], [], None, 0
    for j, raw in enumerate(data["text"]):
        word = raw.strip()
        if not word:
            continue
        key = (data["block_num"][j], data["par_num"][j], data["line_num"][j])
        separator = "" if not chunks else "\n" if key != previous else " "
        chunks.append(separator + word)
        start = length + len(separator)
        length = start + len(word)
        left, top = data["left"][j], data["top"][j]
        box = normalized_box((left, top, left + data["width"][j], top + data["height"][j]), width, height)
        words.append(SourceWord(start=start, end=length, box=box))
        confidence = float(data["conf"][j])
        if confidence >= 0:
            confidences.append(confidence / 100)
        previous = key
    return "".join(chunks), words, confidences


def read_page(page, number: int, selected: OcrOptions, *, force_ocr=False, sort=False) -> PageText:
    text = page.get_text(sort=sort).strip()
    meaningful = len(re.findall(r"[А-Яа-яЁёA-Za-z0-9]", text))
    if not force_ocr and meaningful >= 50 and text.count("\ufffd") < max(4, len(text) * 0.02):
        return PageText(
            number=number, text=text, method="text", confidence=1.0, words=native_words(page, text, sort)
        )
    if not shutil.which("tesseract"):
        raise RuntimeError("Для сканов нужен Tesseract с языками rus и eng. См. README.")
    if page.rect.width * page.rect.height > 2_500_000:
        raise ValueError("Слишком большой размер страницы PDF.")
    if page.rect.width * page.rect.height * (selected.dpi / 72) ** 2 > 50_000_000:
        raise ValueError("Слишком большой растр страницы PDF для выбранного DPI.")
    pix = page.get_pixmap(dpi=selected.dpi, colorspace=pymupdf.csGRAY)
    image = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    if selected.autocontrast:
        image = ImageOps.autocontrast(image)
    text, words, confidences = ocr_data(image, selected.psm, image.width, image.height)
    if selected.repeat_heading and number == 1 and len(text.strip()) > 50:
        heading = image.crop((0, 0, image.width, int(image.height * 0.35)))
        alternate, heading_words, _ = ocr_data(heading, 6, image.width, image.height)
        if alternate:
            offset = len(text) + len("\n\n[Повторное OCR верхней части страницы]\n")
            text += "\n\n[Повторное OCR верхней части страницы]\n" + alternate
            words.extend(
                w.model_copy(update={"start": w.start + offset, "end": w.end + offset}) for w in heading_words
            )
    return PageText(
        number=number,
        text=text,
        method="ocr",
        words=words,
        confidence=round(sum(confidences) / len(confidences), 3) if confidences else 0.0,
    )


@serialized_pdf
def read_source_page(path: Path, number: int, method: str) -> PageText:
    """Read one legacy page without changing facts, review flags or document revision."""
    with pymupdf.open(path) as pdf:
        if number < 1 or number > len(pdf) or pdf.needs_pass:
            raise ValueError("Страница недоступна")
        sort = "O_IP_" in pdf[0].get_text() or "судебных приставов" in pdf[0].get_text().casefold()
        return read_page(pdf[number - 1], number, OcrOptions(), force_ocr=method == "ocr", sort=sort)


@serialized_pdf
def render_page(path: Path, number: int) -> bytes:
    with pymupdf.open(path) as pdf:
        if number < 1 or number > len(pdf):
            raise ValueError("Страница не найдена")
        page = pdf[number - 1]
        if page.rect.width * page.rect.height > 2_500_000:
            raise ValueError("Слишком большой размер страницы PDF.")
        return page.get_pixmap(dpi=135, colorspace=pymupdf.csRGB).tobytes("png")
