"""Exact source anchors and bounded lexical retrieval over every processed page."""

import hashlib
import json
import math
import re
import uuid
from bisect import bisect_left
from collections import Counter
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.domain import PageText, SourceWord
from app.pdf_reader import CACHE_VERSION, read_source_page


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def normalized(text: str):
    """Case/ё/whitespace folding with an offset for every resulting character."""
    chars, offsets = [], []
    for offset, char in enumerate(text):
        if char.isspace():
            if chars and chars[-1] != " ":
                chars.append(" ")
                offsets.append(offset)
        else:
            folded = char.casefold().replace("ё", "е")
            chars.extend(folded)
            offsets.extend([offset] * len(folded))
    if chars and chars[-1] == " ":
        chars.pop()
        offsets.pop()
    return "".join(chars), offsets


def occurrences(text: str, query: str):
    haystack, offsets = normalized(text)
    needle, _ = normalized(query)
    if not needle:
        return
    cursor = 0
    while (found := haystack.find(needle, cursor)) >= 0:
        yield offsets[found], offsets[found + len(needle) - 1] + 1
        cursor = found + len(needle)


def snippet(text, start, end):
    left, right = max(0, start - 90), min(len(text), end + 130)
    return {"text": text[left:right], "start": start - left, "end": end - left}


def word_boxes(page: PageText, start: int, end: int):
    words = [w for w in page.words if w.start < end and w.end > start]
    covered = bytearray(end - start)
    for word in words:
        if not (0 <= word.start < word.end <= len(page.text)):
            return []
        x0, y0, x1, y1 = word.box
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            return []
        for i in range(max(start, word.start), min(end, word.end)):
            covered[i - start] = 1
    if any(not covered[i] and not char.isspace() for i, char in enumerate(page.text[start:end])):
        return []
    return [w.box for w in words]


def legacy_geometry(row, page: PageText, cache_dir: Path) -> PageText:
    """Backfill only when the reread and saved text agree; never overwrite reviewed data."""
    key = text_hash(f"{row['sha256']}:{page.number}:{text_hash(page.text)}:{CACHE_VERSION}:{page.method}")
    cache = cache_dir / "source-geometry" / f"{key}.json"
    try:
        return page.model_copy(
            update={"words": [SourceWord.model_validate(w) for w in json.loads(cache.read_text())]}
        )
    except (OSError, ValueError, TypeError):
        pass
    fresh = read_source_page(Path(row["path"]), page.number, page.method)
    saved_text, saved_offsets = normalized(page.text)
    fresh_text, fresh_offsets = normalized(fresh.text)
    words = []
    if saved_text == fresh_text:
        for word in fresh.words:
            left, right = bisect_left(fresh_offsets, word.start), bisect_left(fresh_offsets, word.end)
            if left < right:
                words.append(
                    word.model_copy(
                        update={"start": saved_offsets[left], "end": saved_offsets[right - 1] + 1}
                    )
                )
    cache.parent.mkdir(parents=True, exist_ok=True)
    # The PDF lock serializes reads; a unique temporary filename also covers multiple API processes.
    temporary = cache.with_suffix(f".{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps([w.model_dump() for w in words]))
    temporary.replace(cache)
    return page.model_copy(update={"words": words})


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    query: str = Field(min_length=1, max_length=240)
    offset: int = Field(default=0, ge=0, le=100000)
    limit: int = Field(default=30, ge=1, le=50)


class LocateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    page: int = Field(ge=1, le=150)
    quote: str = Field(min_length=1, max_length=2000)
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, gt=0)
    page_text_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


def source_router(store, cache_dir):
    router = APIRouter(prefix="/api/documents/{doc_id}/source", tags=["sources"])

    def current(doc_id, revision):
        row = store.get(doc_id)
        if not row:
            raise HTTPException(404, "Документ не найден")
        if row["revision"] != revision:
            raise HTTPException(409, "Документ изменился. Откройте актуальную версию.")
        if not row["result"] or row["status"] in {"queued", "processing", "error"}:
            raise HTTPException(409, "Дождитесь обработки документа.")
        return row

    @router.post("/search")
    def search(doc_id: str, payload: SearchRequest):
        row = current(doc_id, payload.revision)
        if not normalized(payload.query)[0]:
            raise HTTPException(422, "Введите текст для поиска.")
        total, matches = 0, []
        pages = row["result"]["pages"]
        for page in pages:
            for start, end in occurrences(page["text"], payload.query):
                if payload.offset <= total < payload.offset + payload.limit:
                    matches.append(
                        {
                            "page": page["number"],
                            "start": start,
                            "end": end,
                            "quote": page["text"][start:end],
                            "page_text_sha256": text_hash(page["text"]),
                            "snippet": snippet(page["text"], start, end),
                        }
                    )
                total += 1
        current(doc_id, payload.revision)
        return {
            "document_id": doc_id,
            "revision": row["revision"],
            "query": payload.query,
            "matches": matches,
            "total": total,
            "offset": payload.offset,
            "pages_searched": len(pages),
            "empty_pages": sum(not p["text"].strip() for p in pages),
        }

    @router.post("/locate")
    def locate(doc_id: str, payload: LocateRequest):
        row = current(doc_id, payload.revision)
        raw = next((p for p in row["result"]["pages"] if p["number"] == payload.page), None)
        if raw is None:
            raise HTTPException(404, "Страница не найдена")
        page = PageText.model_validate(raw)
        digest = text_hash(page.text)
        if payload.page_text_sha256 and digest != payload.page_text_sha256:
            raise HTTPException(409, "Текст источника изменился. Повторите поиск.")
        if (payload.start is None) != (payload.end is None):
            raise HTTPException(422, "Нужны обе границы фрагмента.")
        if payload.start is not None:
            if payload.end > len(page.text) or page.text[payload.start : payload.end] != payload.quote:
                raise HTTPException(409, "Фрагмент не соответствует сохранённому тексту.")
            ranges = [(payload.start, payload.end)]
        else:
            ranges = list(occurrences(page.text, payload.quote))
        original = Path(row["path"])
        can_render = original.suffix.lower() == ".pdf" and original.is_file()
        if ranges and not page.words and can_render:
            try:
                page = legacy_geometry(row, page, cache_dir)
            except (OSError, ValueError, RuntimeError):
                pass  # Text anchors remain usable when geometry cannot be recovered.
        matches = [
            {
                "page": page.number,
                "start": start,
                "end": end,
                "quote": page.text[start:end],
                "snippet": snippet(page.text, start, end),
                "boxes": word_boxes(page, start, end) if can_render else [],
            }
            for start, end in ranges[:30]
        ]
        current(doc_id, payload.revision)
        return {
            "document_id": doc_id,
            "revision": row["revision"],
            "page": page.number,
            "page_text_sha256": digest,
            "matches": matches,
            "total": len(ranges),
            "original_available": can_render,
        }

    return router


@lru_cache(maxsize=1)
def morphology():
    import pymorphy3

    return pymorphy3.MorphAnalyzer()


@lru_cache(maxsize=8192)
def lemma(word):
    return morphology().parse(word)[0].normal_form if word.isalpha() and len(word) > 2 else word


STOP = {
    "что",
    "как",
    "какой",
    "который",
    "когда",
    "где",
    "почему",
    "откуда",
    "документ",
    "страница",
    "источник",
    "это",
    "для",
    "при",
    "или",
    "быть",
    "весь",
    "проверить",
    "мой",
    "наш",
    "этот",
    "есть",
}


@lru_cache(maxsize=2048)
def tokens(text):
    return tuple(
        term
        for word in re.findall(r"[^\W_]+(?:[-/][^\W_]+)*", text.casefold().replace("ё", "е"))
        if len(word) > 1 and (term := lemma(word)) not in STOP
    )


def passages(rows, size=720):
    for row in rows:
        for page in row["result"]["pages"]:
            text, start = page["text"], 0
            while start < len(text):
                end = min(len(text), start + size)
                if end < len(text):
                    boundary = max(
                        text.rfind("\n", start + size // 2, end), text.rfind(". ", start + size // 2, end)
                    )
                    if boundary > start:
                        end = boundary + 1
                if text[start:end].strip():
                    yield row, page, start, end
                if end == len(text):
                    break
                start = max(start + 1, end - 100)


def retrieve(rows, question):
    """BM25 baseline: all pages are candidates; no LLM or paid indexing."""
    candidates = list(passages(rows))
    query = set(tokens(question))
    bags = [Counter(tokens(page["text"][start:end])) for _, page, start, end in candidates]
    lengths = [sum(bag.values()) for bag in bags]
    average = sum(lengths) / max(1, len(lengths)) or 1
    df = Counter(term for bag in bags for term in query if term in bag)
    scores = []
    for i, bag in enumerate(bags):
        score = 0
        for term in query & bag.keys():
            inverse = math.log(1 + (len(bags) - df[term] + 0.5) / (df[term] + 0.5))
            score += inverse * bag[term] * 2.2 / (bag[term] + 1.2 * (0.25 + 0.75 * lengths[i] / average))
        if score:
            scores.append((score, i))
    ranked = [candidates[i] for _, i in sorted(scores, key=lambda item: (-item[0], item[1]))]
    if not ranked:
        # Broad overview: one opening fragment per document; never claim this proves absence.
        seen = set()
        for item in candidates:
            if item[0]["id"] not in seen:
                ranked.append(item)
                seen.add(item[0]["id"])
    return ranked
