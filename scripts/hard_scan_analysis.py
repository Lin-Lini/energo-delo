"""Research-only judgment fields and automatic orientation; no labels in inference."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

import pymupdf  # noqa: E402
import pytesseract  # noqa: E402
from app.domain import PageText  # noqa: E402
from app.extraction.court import ANY_DATE, extract_court, parse_date  # noqa: E402
from app.extraction.triage import find_markers  # noqa: E402
from PIL import Image  # noqa: E402

from scripts.ocr_benchmark import (  # noqa: E402
    checked_path,
    contains_value,
    distance,
    load_corpus,
    load_run,
    normalize,
    read,
    save,
    sha,
    tesseract_lines,
)

FIELDS = ("case_number", "act_date", "disposition", "awarded_fee_rub", "awarded_principal_rub")
CASE = re.compile(r"(?<!\w)\d{1,3}[аА]?\s*[-–—]\s*\d{1,7}\s*/\s*(?:\d{4}|\d{2})(?!\d)")
DATE = re.compile(ANY_DATE, re.I)
WORDS = ("решил", "решила", "определил", "определила", "постановил", "постановила")
HEADING = re.compile(r"(?<![а-я])(?:" + "|".join(r"\s*".join(w) for w in WORDS) + r")\s*:", re.I)
APPEAL = re.compile(r"(?:решение|определение|постановление)\s+может\s+быть\s+(?:обжаловано|отменено)", re.I)
MONEY = re.compile(
    r"(?<![\d.,])(?P<number>\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?:[,.](?P<cents>\d{1,2}))?\s*(?:\([^)]{1,80}\)\s*)?(?:руб(?:лей|ля|ль)?\.?|р\.)(?![а-я])",
    re.I,
)


def now():
    return datetime.now(timezone.utc).isoformat()


def canonical_case(text):
    return re.sub(r"\s+", "", text).translate(str.maketrans({"–": "-", "—": "-"})).lower()


def amounts(text):
    return [
        (float(m["number"].replace(" ", "").replace("\u00a0", "")) + float("0." + (m["cents"] or "0")), m)
        for m in MONEY.finditer(text)
    ]


def field(value=None, page=None, quote="", state="uncertain"):
    return {"state": "present" if value is not None else state, "value": value, "page": page, "quote": quote}


def evidence_supported(name, item, pages):
    """Mechanical source support, not a proof of correct legal role or interpretation."""
    if item.get("value") is None:
        return item.get("state") in {"absent", "uncertain"}
    if item.get("state") != "present" or not isinstance(item.get("quote"), str):
        return False
    page = next((p for p in pages if p["page"] == item.get("page")), None)
    quote = normalize(item["quote"])
    if not page or not quote or quote not in normalize(page["text"]):
        return False
    value = item["value"]
    if name == "case_number":
        return isinstance(value, str) and any(
            canonical_case(m[0]) == canonical_case(value) for m in CASE.finditer(quote)
        )
    if name == "act_date":
        return any(parse_date(m[0]) == value for m in DATE.finditer(quote))
    if name.endswith("_rub"):
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and any(abs(v - value) < 0.001 for v, _ in amounts(quote))
        )
    return value in {"upheld", "partial_grant", "grant", "obligation_ordered", "deny"}


def analyze(pages):
    result = {name: field() for name in FIELDS}
    diagnostics = []
    if not pages:
        return {"fields": result, "diagnostics": ["no_pages"]}
    first = normalize(pages[0]["text"])
    narrative = re.search(r"\b(?:рассмотрев|рассмотрела|рассмотрел|установил[а]?)\b", first, re.I)
    header = first[: narrative.start()] if narrative else first[:2500]
    matches = list(CASE.finditer(first[:5000]))
    # Current case is normally in the heading, otherwise the first unique case in the first page.
    preferred = list(CASE.finditer(header)) or matches
    if len({canonical_case(m[0]) for m in preferred}) == 1:
        m = preferred[0]
        result["case_number"] = field(canonical_case(m[0]), pages[0]["page"], m[0])
    previous_date_end = 0
    for m in DATE.finditer(header):
        before = header[max(previous_date_end, m.start() - 90) : m.start()].lower()
        previous_date_end = m.end()
        if re.search(r"мотивирован|изготовлен|составлен|законную силу", before):
            continue
        if value := parse_date(m[0]):
            result["act_date"] = field(value, pages[0]["page"], m[0])
            break
    text, boundaries = "", []
    for page in pages:
        boundaries.append((len(text), page["page"]))
        text += normalize(page["text"]) + "\n"
    headings = list(HEADING.finditer(text))
    if not headings:
        diagnostics.append("operative_heading_missing")
        return {"fields": result, "diagnostics": diagnostics}
    start = headings[-1].end()
    end = APPEAL.search(text, start)
    operative = text[start : end.start() if end else len(text)]

    def anchored(value, match):
        offset = start + match.start()
        page_number = next(n for pos, n in reversed(boundaries) if pos <= offset)
        return field(value, page_number, match[0])

    for value, pattern in [
        ("upheld", r"оставить\s+без\s+изменения"),
        ("partial_grant", r"удовлетворить\s+частично|частично\s+удовлетворить"),
        ("grant", r"\bудовлетворить\b"),
        ("obligation_ordered", r"\bобязать\b"),
        ("deny", r"в\s+(?:иске|удовлетворении[^.;]{0,120})\s+отказать"),
    ]:
        if m := re.search(pattern, operative, re.I):
            result["disposition"] = anchored(value, m)
            break
    for name in ("awarded_fee_rub", "awarded_principal_rub"):
        result[name] = field(state="absent")
    candidates = defaultdict(list)
    # Read award clauses, not numbers from the narrative, requested relief or appeal instructions.
    for m in re.finditer(
        r"\bвзыскать\b(?:(?!\bвзыскать\b).){0,900}?" + MONEY.pattern, operative, re.I | re.S
    ):
        money = amounts(m[0])
        if not money:
            continue
        clause = m[0].lower()
        if re.search(r"пошлин", clause) and not re.search(r"задолж|основн\w*\s+долг", clause):
            candidates["awarded_fee_rub"].append(anchored(money[-1][0], m))
        elif re.search(r"задолж|основн\w*\s+долг", clause) and not re.search(r"пошлин|пени|штраф", clause):
            candidates["awarded_principal_rub"].append(anchored(money[-1][0], m))
    for name, values in candidates.items():
        result[name] = values[0] if len({v["value"] for v in values}) == 1 else field()
    for name, item in result.items():
        if not evidence_supported(name, item, pages):
            diagnostics.append("unsupported_" + name)
            result[name] = field()
    return {"fields": result, "diagnostics": diagnostics}


def archive(output):
    files = [Path(__file__), ROOT / "scripts/ocr_benchmark.py", ROOT / "scripts/hard_scan_api.py"]
    files += [ROOT / "scripts/hard_scan_orientation_replay.py"]
    files += [
        ROOT / "scripts/research_api.py",
        ROOT / "scripts/research.py",
        ROOT / "pyproject.toml",
        ROOT / "uv.lock",
    ]
    files += list((ROOT / "backend/app").rglob("*.py"))
    with zipfile.ZipFile(output / "source.zip", "x", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            if p.is_file():
                z.write(p, p.relative_to(ROOT))
    return sha(output / "source.zip")


def checked_run(corpus, run):
    manifest, protocol, _ = load_corpus(corpus)
    state, rows = load_run(
        run,
        sha(corpus / "manifest.json"),
        sha(corpus / "protocol.json"),
        {p["id"]: p for p in manifest["pages"]},
    )
    expected = {p["id"]: p for p in manifest["pages"]}
    for row in rows:
        if any(
            row[k] != expected[row["id"]][k] for k in ("document_id", "page", "group_id", "split", "stratum")
        ):
            raise ValueError("Page metadata mismatch")
    return manifest, protocol, state, rows


def run_analysis(corpus, runs, output):
    if output.exists():
        raise ValueError("Output already exists")
    output.mkdir(parents=True)
    metadata = {
        "schema": "energo-hard-analysis-run/1",
        "state": "running",
        "created_at": now(),
        "corpus_sha256": sha(corpus / "manifest.json"),
        "protocol_sha256": sha(corpus / "protocol.json"),
        "source_sha256": archive(output),
        "method": "research-rules-v1",
        "runs": {},
    }
    save(output / "manifest.json", metadata)
    predictions = []
    for path in runs:
        _, _, state, rows = checked_run(corpus, path)
        engine = state["engine"]["engine"]
        if engine in metadata["runs"]:
            raise ValueError("Duplicate engine")
        metadata["runs"][engine] = {
            "manifest_sha256": sha(path / "manifest.json"),
            "predictions_sha256": sha(path / "predictions.jsonl"),
        }
        groups = defaultdict(list)
        for row in rows:
            groups[row["document_id"]].append(row)
        for did, pages in groups.items():
            pages.sort(key=lambda x: x["page"])
            result = analyze(pages)
            production_pages = [PageText(number=p["page"], text=p["text"], method="ocr") for p in pages]
            production = extract_court(production_pages, did + ".pdf")
            markers = find_markers(production_pages)
            predictions.append(
                {
                    "document_id": did,
                    "engine": engine,
                    "ocr_failed": any("error" in p for p in pages),
                    **result,
                    "production": {
                        "document_type": production.document_type,
                        "fields": {
                            k: v.model_dump() for k, v in production.fields.items() if v.value is not None
                        },
                        "markers": [m.model_dump() for m in markers],
                    },
                }
            )
    save(output / "predictions.json", predictions)
    metadata.update(state="completed", predictions_sha256=sha(output / "predictions.json"))
    save(output / "manifest.json", metadata)


def orientation(corpus, baseline, output):
    started = time.monotonic()
    manifest, protocol, state, rows = checked_run(corpus, baseline)
    if state["engine"]["engine"] != "tesseract" or output.exists():
        raise ValueError("Use original Tesseract and a new output directory")
    output.mkdir(parents=True)
    documents = {d["id"]: d for d in manifest["documents"]}
    metadata = dict(state)
    metadata.update(
        state="running",
        started_at=now(),
        source_sha256=archive(output),
        engine={
            "engine": "tesseract-osd",
            "base": state["engine"],
            "orientation": protocol["orientation_ablation"],
        },
        base_manifest_sha256=sha(baseline / "manifest.json"),
    )
    save(output / "manifest.json", metadata)
    with (output / "predictions.jsonl").open("x") as handle:
        for old in rows:
            row = dict(old)
            tick = time.monotonic()
            with pymupdf.open(checked_path(corpus, documents[row["document_id"]]["path"])) as doc:
                pix = doc[row["page"] - 1].get_pixmap(dpi=300, colorspace=pymupdf.csGRAY, alpha=False)
                path = output / "current-page.png"
                pix.save(path)
            if sha(path) != row.get("image_sha256"):
                raise ValueError("Raster differs from original run")
            row["orientation"] = {"rotate": 0, "status": "unchanged"}
            try:
                osd = pytesseract.image_to_osd(str(path), output_type=pytesseract.Output.DICT, timeout=60)
                row["orientation"]["osd"] = osd
                angle = int(osd["rotate"])
                if (
                    angle in (90, 180, 270)
                    and osd["orientation_conf"]
                    >= protocol["orientation_ablation"]["minimum_orientation_confidence"]
                ):
                    with Image.open(path) as im:
                        im.rotate(-angle, expand=True).save(path)
                    row["parent_image_sha256"] = old["image_sha256"]
                    row["image_sha256"] = sha(path)
                    with Image.open(path) as im:
                        row["width"], row["height"] = im.size
                        row["lines"] = tesseract_lines(im)
                    row["text"] = "\n".join(line["text"] for line in row["lines"])
                    row["orientation"].update(rotate=angle, status="rotated")
                    row.pop("error", None)
            except pytesseract.TesseractError:
                row["orientation"]["status"] = "osd_failed_kept_baseline"
            except Exception as error:
                row.update(error=type(error).__name__, text="", lines=[])
            row["orientation"]["seconds"] = time.monotonic() - tick
            row["seconds"] = old["seconds"] + row["orientation"]["seconds"]
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
            print(row["id"], row["orientation"]["rotate"], row["orientation"]["status"], flush=True)
    path.unlink(missing_ok=True)
    metadata.update(
        state="completed",
        predictions_sha256=sha(output / "predictions.jsonl"),
        elapsed_seconds=time.monotonic() - started,
    )
    save(output / "manifest.json", metadata)


def select_paid(corpus, tess, apple):
    _, _, _, left = checked_run(corpus, tess)
    _, _, _, right = checked_run(corpus, apple)
    groups = defaultdict(list)
    for a, b in zip(left, right, strict=True):
        if a["id"] != b["id"] or a.get("image_sha256") != b.get("image_sha256"):
            raise ValueError("Unpaired rasters")
        if a.get("error") or b.get("error"):
            raise ValueError("Do not send failed OCR to paid analysis")
        x, y = normalize(a["text"]), normalize(b["text"])
        if not max(len(x), len(y)):
            continue
        groups[a["document_id"]].append(distance(x, y) / max(len(x), len(y)))
    ranking = sorted(
        [{"document_id": k, "mean_disagreement": sum(v) / len(v)} for k, v in groups.items()],
        key=lambda x: (-x["mean_disagreement"], x["document_id"]),
    )
    return {
        "ranking": ranking,
        "selected": [x["document_id"] for x in ranking[:2]],
        "rule": "Frozen protocol; no annotation access; empty OCR pair excluded, no visual blank label read.",
    }


def score(gold, predicted, failed=False):
    if failed:
        return "failed"
    value = predicted.get("value")
    if predicted.get("state") == "uncertain":
        return "abstained"
    if gold["state"] == "present":
        if predicted.get("state") == "absent":
            return "wrong"
        return (
            "correct_present"
            if value == gold["value"] and predicted.get("supported", True)
            else ("abstained" if value is None else "wrong")
        )
    return "correct_absence" if value is None and predicted.get("state") == "absent" else "false_positive"


def retained_mention(text, surface):
    # A printed year often touches its unit (2018г.). The unit is not part of
    # the annotated date/case value; never count it as a lost OCR digit.
    separated = re.sub(r"(?<=\d)(?=г(?:ода)?(?:\.|\s|$))", " ", text, flags=re.I)
    return contains_value(separated, surface)


def evaluate(corpus, runs, analysis, output, api=None):
    if output.exists():
        raise ValueError("Evaluation already exists")
    manifest, protocol, _ = load_corpus(corpus)
    if sha(corpus / "annotations.json") != protocol["annotations_sha256"]:
        raise ValueError("Annotations changed")
    gold = read(corpus / "annotations.json")
    labels = {d["document_id"]: d["fields"] for d in gold["documents"]}
    if set(labels) != {d["id"] for d in manifest["documents"]}:
        raise ValueError("Gold coverage differs")
    report = {
        "created_at": now(),
        "schema": "energo-hard-scan-evaluation/2",
        "metric_revision": "v2 separates the printed year unit г./года before literal mention matching; v1 archived unchanged. No digit repair or Cyrillic/Latin substitution. Analysis scoring unchanged.",
        "protocol_sha256": sha(corpus / "protocol.json"),
        "annotations_sha256": sha(corpus / "annotations.json"),
        "human_review": gold["human_review"],
        "limitations": protocol["limitations"],
        "ocr": {},
        "analysis": {},
        "rows": [],
    }
    rasters = {}
    source_rows = {}
    for path in runs:
        _, _, state, rows = checked_run(corpus, path)
        engine = state["engine"]["engine"]
        by_id = {r["id"]: r for r in rows}
        source_rows[engine] = rows
        for row in rows:
            source_hash = row.get("parent_image_sha256", row.get("image_sha256"))
            if row["id"] in rasters and rasters[row["id"]] != source_hash:
                raise ValueError("Original rasters differ")
            rasters[row["id"]] = source_hash
        mentions = []
        for m in gold["ocr_mentions"]:
            row = by_id[f"{m['document_id']}-p{m['page']}"]
            mentions.append(
                m | {"retained": not row.get("error") and retained_mention(row["text"], m["surface"])}
            )
        report["ocr"][engine] = {
            "mentions": mentions,
            "retained": sum(m["retained"] for m in mentions),
            "total": len(mentions),
            "failed_pages": sum("error" in r for r in rows),
            "blank_pages": [
                {"id": p, "text": by_id[p]["text"], "characters": len(normalize(by_id[p]["text"]))}
                for p in gold["blank_pages"]
            ],
            "orientation": [{"id": r["id"], **r["orientation"]} for r in rows if "orientation" in r],
        }
    metadata = read(analysis / "manifest.json")
    if (
        metadata["state"] != "completed"
        or metadata["predictions_sha256"] != sha(analysis / "predictions.json")
        or metadata["source_sha256"] != sha(analysis / "source.zip")
        or metadata["protocol_sha256"] != report["protocol_sha256"]
    ):
        raise ValueError("Invalid analysis provenance")
    predictions = read(analysis / "predictions.json")
    expected = {(d["id"], engine) for d in manifest["documents"] for engine in metadata["runs"]}
    if (
        len(predictions) != len(expected)
        or {(p["document_id"], p["engine"]) for p in predictions} != expected
    ):
        raise ValueError("Analysis coverage differs")
    for engine, info in metadata["runs"].items():
        path = next(p for p in runs if read(p / "manifest.json")["engine"]["engine"] == engine)
        if info["manifest_sha256"] != sha(path / "manifest.json") or info["predictions_sha256"] != sha(
            path / "predictions.jsonl"
        ):
            raise ValueError("Analysis OCR input changed")
    if api:
        state = read(api / "manifest.json")
        if (
            state["state"] not in {"completed", "halted"}
            or state["predictions_sha256"] != sha(api / "predictions.json")
            or state["source_sha256"] != sha(api / "source.zip")
            or state["protocol_sha256"] != report["protocol_sha256"]
            or state["ledger_sha256"] != sha(api / "ledger.json")
        ):
            raise ValueError("Invalid API run")
        predictions += read(api / "predictions.json")
        report["api_budget"] = read(api / "ledger.json")
    for pred in predictions:
        key = pred.get("method", "rules") + ":" + pred["engine"]
        counts = report["analysis"].setdefault(key, {})
        pages = [r for r in source_rows[pred["engine"]] if r["document_id"] == pred["document_id"]]
        for name in FIELDS:
            candidate = pred["fields"][name]
            supported = evidence_supported(name, candidate, pages)
            candidate = candidate | {"supported": supported}
            outcome = score(
                labels[pred["document_id"]][name],
                candidate,
                pred.get("ocr_failed", False) or bool(pred.get("error")),
            )
            if pred.get("error") == "not_sent":
                outcome = "not_run"
            counts[outcome] = counts.get(outcome, 0) + 1
            report["rows"].append(
                {
                    "document_id": pred["document_id"],
                    "method": key,
                    "field": name,
                    "gold": labels[pred["document_id"]][name],
                    "prediction": candidate,
                    "outcome": outcome,
                }
            )
    output.mkdir(parents=True)
    report["evaluator_source_sha256"] = archive(output)
    save(output / "evaluation.json", report)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["orient", "analyze", "evaluate", "select"])
    p.add_argument("--corpus", type=Path, required=True)
    p.add_argument("--runs", type=Path, nargs="+", required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--analysis", type=Path)
    p.add_argument("--api", type=Path)
    a = p.parse_args()
    if a.action == "orient":
        orientation(a.corpus, a.runs[0], a.output)
    elif a.action == "analyze":
        run_analysis(a.corpus, a.runs, a.output)
    elif a.action == "evaluate":
        report = evaluate(a.corpus, a.runs, a.analysis, a.output, a.api)
        print(json.dumps(report["analysis"], ensure_ascii=False, indent=2))
    else:
        if a.output.exists():
            raise ValueError("Selection already exists")
        save(a.output, select_paid(a.corpus, *a.runs))


if __name__ == "__main__":
    main()
