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

from app.domain import PageText

CACHE_VERSION = "pdf-v5-rus-eng-300-heading"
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
            text = page.get_text().strip()
            if "O_IP_" in pdf[0].get_text() or "судебных приставов" in pdf[0].get_text().casefold():
                text = page.get_text(sort=True).strip()
            meaningful = len(re.findall(r"[А-Яа-яЁёA-Za-z0-9]", text))
            if not force_ocr and meaningful >= 50 and text.count("\ufffd") < max(4, len(text) * 0.02):
                pages.append(PageText(number=i + 1, text=text, method="text", confidence=1.0))
                continue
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
            data = pytesseract.image_to_data(
                image, lang="rus+eng", config=f"--psm {selected.psm}",
                output_type=pytesseract.Output.DICT, timeout=90
            )
            lines: dict[tuple, list[str]] = {}
            confidences = []
            for j, word in enumerate(data["text"]):
                if not word.strip():
                    continue
                key = (data["block_num"][j], data["par_num"][j], data["line_num"][j])
                lines.setdefault(key, []).append(word)
                confidence = float(data["conf"][j])
                if confidence >= 0:
                    confidences.append(confidence / 100)
            text = "\n".join(" ".join(words) for words in lines.values())
            if selected.repeat_heading and i == 0 and len(text.strip()) > 50:
                heading = image.crop((0, 0, image.width, int(image.height * 0.35)))
                alternate = pytesseract.image_to_string(
                    heading, lang="rus+eng", config="--psm 6", timeout=45
                ).strip()
                if alternate:
                    text += "\n\n[Повторное OCR верхней части страницы]\n" + alternate
            pages.append(
                PageText(
                    number=i + 1,
                    text=text,
                    method="ocr",
                    confidence=round(sum(confidences) / len(confidences), 3) if confidences else 0.0,
                )
            )
    if cache_path:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        temp = cache_path.with_suffix(f".{os.getpid()}.tmp")
        temp.write_text(json.dumps([p.model_dump() for p in pages], ensure_ascii=False), encoding="utf-8")
        temp.replace(cache_path)
    return pages


@serialized_pdf
def render_page(path: Path, number: int) -> bytes:
    with pymupdf.open(path) as pdf:
        if number < 1 or number > len(pdf):
            raise ValueError("Страница не найдена")
        page = pdf[number - 1]
        if page.rect.width * page.rect.height > 2_500_000:
            raise ValueError("Слишком большой размер страницы PDF.")
        return page.get_pixmap(dpi=135, colorspace=pymupdf.csRGB).tobytes("png")
