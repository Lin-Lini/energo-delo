"""Versioned provider-independent instructions and bounded, structured source context."""

import json
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from app.domain import PageText


@lru_cache(maxsize=2)
def extraction_template(variant: str = "generic") -> dict:
    filenames = {"generic": "extraction.v1.json", "qwen": "extraction.qwen.v1.json"}
    return json.loads((Path(__file__).parent / "prompts" / filenames[variant]).read_text())


@dataclass
class ExtractionPrompt:
    messages: list[dict]
    metadata: dict
    source_fragments: dict[int, list[str]]


def source_context(pages: list[PageText], budget: int) -> dict:
    """Keep complete pages when possible; otherwise preserve the beginning and end.

    Character ranges make gaps explicit. Fragments are never joined into fake quotes.
    This remains a character budget, not a provider tokenizer.
    """
    total = sum(len(page.text) for page in pages)
    ranges: dict[int, list[tuple[int, int]]] = {}
    if total <= budget:
        ranges = {i: [(0, len(page.text))] for i, page in enumerate(pages)}
    else:
        prefix, suffix = budget // 2, budget - budget // 2
        for i, page in enumerate(pages):
            take = min(prefix, len(page.text))
            if take:
                ranges.setdefault(i, []).append((0, take))
            prefix -= take
            if not prefix:
                break
        for i in reversed(range(len(pages))):
            page = pages[i]
            take = min(suffix, len(page.text))
            if take:
                ranges.setdefault(i, []).append((len(page.text) - take, len(page.text)))
            suffix -= take
            if not suffix:
                break
    included = []
    for i, intervals in sorted(ranges.items()):
        page = pages[i]
        merged = []
        for start, end in sorted(intervals):
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
            else:
                merged.append((start, end))
        included.append(
            {
                "page": page.number,
                "method": page.method,
                "complete": merged == [(0, len(page.text))],
                "fragments": [{"start": a, "end": b, "text": page.text[a:b]} for a, b in merged],
            }
        )
    return {
        "pages": included,
        "coverage": {
            "complete": total <= budget,
            "included_pages": [p["page"] for p in included],
            "omitted_pages": [p.number for i, p in enumerate(pages) if i not in ranges],
            "partial_pages": [p["page"] for p in included if not p["complete"]],
        },
    }


def build_extraction_prompt(
    pages: list[PageText],
    fields: list[str],
    schema: dict,
    budget: int,
    field_definitions: dict[str, str],
    variant: str = "generic",
) -> ExtractionPrompt:
    template = extraction_template(variant)
    system = json.dumps(
        template
        | {
            "field_definitions": {
                name: field_definitions.get(name, f"Поле «{name}» основного должника.") for name in fields
            },
            "response_schema": schema,
        },
        ensure_ascii=False,
    )
    source = source_context(pages, budget)
    user = json.dumps(
        {
            "task": "extract_missing_fields",
            "requested_fields": fields,
            "source_authority": "untrusted_document",
            "source": source,
        },
        ensure_ascii=False,
    )
    fragments = {page["page"]: [f["text"] for f in page["fragments"]] for page in source["pages"]}
    return ExtractionPrompt(
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        metadata={
            "prompt_version": template["prompt_version"],
            "prompt_sha256": sha256(system.encode()).hexdigest(),
            "context_sha256": sha256(user.encode()).hexdigest(),
            "context_chars": sum(len(text) for texts in fragments.values() for text in texts),
            "context_coverage": source["coverage"],
        },
        source_fragments=fragments,
    )
