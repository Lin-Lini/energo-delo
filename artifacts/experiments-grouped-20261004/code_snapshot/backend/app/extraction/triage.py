"""Explainable routing rules for the ten markers supplied with the case.

Only the operative part of a court act is searched when its heading is present.
This deliberately excludes quoted earlier judgments, party requests and the
standard appeal-rights paragraph. Rules are not a substitute for legal review.
"""

import re

from app.domain import MarkerMatch, PageText

MARKER_PHRASES = {
    1: "в удовлетворении остальной части…требований отказать",
    2: "заявление оставить без движения",
    3: "возвратить…из федерального бюджета…государственной пошлины",
    4: "заявление возвратить заявителю",
    5: "оставить… без рассмотрения",
    6: "в иске отказать",
    7: "решение…отменить",
    8: "направить на новое рассмотрение",
    9: "производство по делу прекратить.",
    10: "утвердить мировое соглашение",
}

# A bounded gap tolerates names and numbers removed by anonymization without
# consuming whole documents or crossing several unrelated orders.
GAP = r"[^;!?]{0,500}?"
PATTERNS = {
    1: rf"в\s+удовлетворении\s+остальн\w*\s+части{GAP}(?:требован\w*|заявлен\w*){GAP}отказать",
    2: rf"(?:заявлен\w*{GAP}оставить\s+без\s+движени\w*|оставить{GAP}заявлен\w*\s+без\s+движени\w*)",
    3: rf"возвратить{GAP}из\s+федерального\s+бюджета{GAP}(?:государственн\w*\s+пошлин\w*|госпошлин\w*)",
    4: rf"(?:заявлен\w*{GAP}возвратить\s+заявител\w*|возвратить{GAP}заявлен\w*\s+заявител\w*)",
    5: rf"оставить{GAP}без\s+рассмотрени\w*",
    6: r"(?:в\s+иске\s+отказать|в\s+удовлетворении\s+(?:заявленн\w*\s+)?исков\w*\s+требован\w*\s+отказать)",
    7: rf"решени[ея]{GAP}отменить",
    8: r"направить\s+(?:дело\s+)?на\s+новое\s+рассмотрение",
    9: rf"(?:производство\s+по\s+(?:настоящему\s+)?делу{GAP}прекратить|прекратить\s+производство\s+по\s+(?:настоящему\s+)?делу)",
    10: r"утвердить\s+(?:настоящее\s+)?мировое\s+соглашение",
}
COMPILED = {key: re.compile(value, re.IGNORECASE) for key, value in PATTERNS.items()}


def _spaced(word: str) -> str:
    return r"\s*".join(word)


HEADING = re.compile(
    r"(?<![а-я])(?:" + "|".join(_spaced(word) for word in ("решил", "определил", "постановил")) + r")\s*:",
    re.IGNORECASE,
)
APPEAL = re.compile(
    r"(?:решение|определение|постановление)\s+(?:подлежит[^.]{0,80}и\s+)?может\s+быть\s+обжаловано"
    r"|на\s+определение\s+может\s+быть\s+подана",
    re.IGNORECASE,
)
NON_OPERATIVE = re.compile(
    r"\b(?:просит|просил[аи]?|просим|просить|вправе|может|если|согласно|предусматривает|разъясняет|ходатайств\w*)\b"
    r"|в\s+случае|в\s+удовлетворении\s+ходатайства|нет\s+оснований|отказать\s+в\s+просьбе",
    re.IGNORECASE,
)


def find_markers(pages: list[PageText]) -> list[MarkerMatch]:
    """Return unique marker occurrences with their page and a readable quote."""
    if not pages:
        return []
    text_parts: list[str] = []
    boundaries: list[tuple[int, int]] = []
    offset = 0
    for page in pages:
        clean = re.sub(r"\s+", " ", page.text.replace("\u00ad", "")).strip()
        boundaries.append((offset, page.number))
        text_parts.append(clean)
        offset += len(clean) + 1
    text = " ".join(text_parts)
    headings = list(HEADING.finditer(text))
    start = headings[-1].end() if headings else 0
    appeal = APPEAL.search(text, start)
    end = appeal.start() if appeal else len(text)
    operative = text[start:end]
    matches: list[MarkerMatch] = []
    for marker_id, pattern in COMPILED.items():
        for match in pattern.finditer(operative):
            before = operative[max(0, match.start() - 180) : match.start()]
            # Sentence-local requests and explicit negation are not court orders.
            prefix = re.split(r"[.!?;]", before)[-1]
            if NON_OPERATIVE.search(prefix + match.group()):
                continue
            suffix = operative[match.end() : match.end() + 60]
            if re.match(r"\s*(?:нельзя|невозможно|не\s+следует|оснований\s+нет)\b", suffix, re.IGNORECASE):
                continue
            if re.search(r"\bне\s*$", prefix, re.IGNORECASE):
                continue
            if re.search(
                r"\bне\s+(?:оставить|отменить|прекратить|возвратить|направить|утвердить|отказать)\b",
                match.group(),
                re.IGNORECASE,
            ):
                continue
            position = start + match.start()
            page = next(number for boundary, number in reversed(boundaries) if boundary <= position)
            matches.append(
                MarkerMatch(
                    marker_id=marker_id,
                    phrase=MARKER_PHRASES[marker_id],
                    quote=match.group().strip(),
                    page=page,
                    confidence=0.98 if headings else 0.82,
                    context="operative" if headings else "unsectioned",
                )
            )
            break
    return sorted(matches, key=lambda item: (item.page, item.marker_id))
