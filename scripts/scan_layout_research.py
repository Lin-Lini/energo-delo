"""Local ablations: conservative field normalization, reading order and split OCR.

Research only. Frozen v1 code, OCR and annotations are never overwritten.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
import time
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402
from PIL import Image  # noqa: E402

from scripts import hard_scan_analysis as v1  # noqa: E402
from scripts.ocr_benchmark import (  # noqa: E402
    checked_path,
    load_corpus,
    normalize,
    prepare_engine,
    read,
    save,
    sha,
)

CASE = re.compile(
    r"(?<![\w/-])\d{1,3}[аАaA]?\s*[-–—]\s*\d{1,7}\s*/\s*"
    r"(?:\d(?:[ \t]*\d){3}|\d[ \t]*\d)(?![ \t]*\d)(?=$|[^\w]|г(?:ода)?(?:\.|\s|$))"
)
NARRATIVE = re.compile(r"\b(?:рассмотрев|рассмотрела|рассмотрел|установил[а]?)\b|\bв\s+составе\b", re.I)
TITLE = re.compile(r"\b(?:решение|определение|постановление)\b|именем\s+российской", re.I)
OTHER_DATE = re.compile(r"мотивирован|изготовлен|составлен|законную силу|доверенн|договор|уведомлен", re.I)


def case_candidates(text):
    # Split the literal numero sign BEFORE NFKC turns it into the letters 'No'.
    prepared = normalize(text.replace("№", "№ "))
    candidates = []
    for match in CASE.finditer(prepared):
        raw = match[0]
        value = re.sub(r"\s+", "", raw).lower().replace("a", "а")
        operations = []
        if re.search(r"[aA]", raw):
            operations.append("latin_a_in_case_suffix_to_cyrillic")
        if re.search(r"/\s*\d+\s+\d", raw):
            operations.append("join_year_digits_without_changing_digits")
        if "№" in text:
            operations.append("numero_boundary_before_nfkc")
        candidates.append({"value": value, "quote": raw, "operations": operations})
    return candidates


def header(text):
    text = normalize(text)
    stop = NARRATIVE.search(text)
    return text[: min(stop.start() if stop else len(text), 2500)]


def supported(name, item, pages):
    if name != "case_number" or item["value"] is None:
        return v1.evidence_supported(name, item, pages)
    page = next((p for p in pages if p["page"] == item["page"]), None)
    return bool(
        page
        and normalize(item["quote"]) in normalize(page["text"])
        and any(c["value"] == item["value"] for c in case_candidates(item["quote"]))
    )


def analyze(pages):
    result = v1.analyze(pages)
    result["normalization_audit"] = []
    if not pages:
        return result
    first = pages[0]
    first_text = first.get("logical_regions", [{}])[0].get("text", first["text"])
    # Case parsing needs access to the literal numero before normalization.
    stop = NARRATIVE.search(first_text)
    case_header = first_text[: min(stop.start() if stop else len(first_text), 2500)]
    candidates = case_candidates(case_header)
    result["fields"]["case_number"] = v1.field()
    if len({c["value"] for c in candidates}) == 1:
        c = candidates[0]
        result["fields"]["case_number"] = v1.field(c["value"], first["page"], c["quote"])
        result["normalization_audit"] = candidates
    elif candidates:
        result["diagnostics"].append("conflicting_header_case_numbers")

    h = header(first_text)
    result["fields"]["act_date"] = v1.field()
    dates, end = [], 0
    if TITLE.search(h):
        for m in v1.DATE.finditer(h):
            context = h[max(end, m.start() - 90) : m.start()]
            end = m.end()
            if not OTHER_DATE.search(context) and (value := v1.parse_date(m[0])):
                dates.append((value, m[0]))
    if len({d[0] for d in dates}) == 1:
        result["fields"]["act_date"] = v1.field(dates[0][0], first["page"], dates[0][1])
    else:
        result["diagnostics"].append("missing_or_conflicting_header_date")

    # Do not downgrade an unreadable explicit disposition to a later obligation.
    text = normalize("\n".join(p["text"] for p in pages))
    headings = list(v1.HEADING.finditer(text))
    if headings and result["fields"]["disposition"]["value"] == "obligation_ordered":
        prefix = text[headings[-1].end() :][:350]
        if re.search(r"исков\w*\s+требован", prefix, re.I):
            result["fields"]["disposition"] = v1.field()
            result["diagnostics"].append("unresolved_explicit_disposition_before_obligation")
    for name, item in result["fields"].items():
        if not supported(name, item, pages):
            result["fields"][name] = v1.field()
            result["diagnostics"].append("unsupported_v2_" + name)
    return result


def gutter(image, lines):
    """Heuristic spread gate, not a general-purpose document layout classifier."""
    w, h = image.size
    if w / h < 1.25:
        return {"accepted": False, "reason": "portrait_or_square"}
    ink = image.convert("L").point(lambda p: 255 if p < 180 else 0)
    center = ink.crop((0, int(h * 0.08), w, int(h * 0.92)))
    fractions = [p / 255 for p in center.resize((w, 1), Image.Resampling.BOX).tobytes()]
    if sum(fractions) / w < 0.001:
        return {"accepted": False, "reason": "blank"}
    radius = max(2, int(w * 0.008))
    sums = [0.0]
    for value in fractions:
        sums.append(sums[-1] + value)
    smooth = {
        x: (sums[x + radius + 1] - sums[x - radius]) / (2 * radius + 1)
        for x in range(int(w * 0.45), int(w * 0.55) + 1)
    }
    choices = range(int(w * 0.45), int(w * 0.55) + 1)
    cut = min(choices, key=lambda x: (round(float(smooth[x]), 5), abs(x - w / 2)))
    crossing = [
        line
        for line in lines
        if line["bbox_pixels"][0] < cut - radius and line["bbox_pixels"][2] > cut + radius
    ]
    accepted = float(smooth[cut]) <= 0.015 and not crossing
    return {
        "accepted": accepted,
        "reason": "central_gutter" if accepted else "ink_or_crossing_text",
        "cut_x": cut,
        "strip_radius": radius,
        "ink_fraction": float(smooth[cut]),
        "crossing_boxes": len(crossing),
    }


def ordered_regions(lines, cut, width, height):
    regions = []
    for index, (left, right) in enumerate(((0, cut), (cut, width))):
        selected = [
            copy.deepcopy(line) for line in lines if (sum(line["bbox_pixels"][::2]) / 2 < cut) == (index == 0)
        ]
        selected.sort(key=lambda line: (line["bbox_pixels"][1], line["bbox_pixels"][0]))
        regions.append(
            {
                "index": index,
                "bbox_pixels": [left, 0, right, height],
                "lines": selected,
                "text": "\n".join(line["text"] for line in selected),
            }
        )
    return regions


def archive(output):
    v1.archive(output)
    with zipfile.ZipFile(output / "source.zip", "a", zipfile.ZIP_DEFLATED) as z:
        z.write(__file__, "scripts/scan_layout_research.py")
    return sha(output / "source.zip")


def checked_plan(path):
    plan = read(path)
    for filename, expected in plan["source_sha256"].items():
        if sha(ROOT / filename) != expected:
            raise ValueError("Source changed after policy freeze: " + filename)
    return plan


def layout(corpus, baseline, output, plan, mode):
    policy = checked_plan(plan)
    manifest, _, state, rows = v1.checked_run(corpus, baseline)
    if output.exists():
        raise ValueError("Output already exists")
    output.mkdir(parents=True)
    base_engine = state["engine"]["engine"].removesuffix("-osd")
    engine_name = state["engine"]["engine"] + "-" + mode
    metadata = copy.deepcopy(state)
    metadata.update(
        state="running",
        started_at=v1.now(),
        source_sha256=archive(output),
        policy=policy,
        policy_sha256=sha(plan),
        baseline_manifest_sha256=sha(baseline / "manifest.json"),
    )
    metadata["engine"] = {"engine": engine_name, "base": state["engine"], "layout_mode": mode}
    save(output / "manifest.json", metadata)
    docs = {d["id"]: d for d in manifest["documents"]}
    recognize = None
    with (output / "predictions.jsonl").open("x") as handle:
        for old in rows:
            row = copy.deepcopy(old)
            tick = time.monotonic()
            path = output / "current-page.png"
            with pymupdf.open(checked_path(corpus, docs[row["document_id"]]["path"])) as doc:
                doc[row["page"] - 1].get_pixmap(dpi=300, colorspace=pymupdf.csGRAY, alpha=False).save(path)
            if sha(path) != row.get("parent_image_sha256", row["image_sha256"]):
                raise ValueError("Original raster mismatch")
            angle = row.get("orientation", {}).get("rotate", 0)
            with Image.open(path) as raw:
                im = raw.rotate(-angle, expand=True)
                if angle:
                    im.save(path)
                if sha(path) != row["image_sha256"]:
                    raise ValueError("Oriented raster mismatch")
                decision = gutter(im, row["lines"])
                row["layout"] = decision | {"mode": mode, "bbox_frame": "oriented_physical_page"}
                if decision["accepted"] and not row.get("error"):
                    regions = ordered_regions(row["lines"], decision["cut_x"], im.width, im.height)
                    if mode == "split":
                        if recognize is None:
                            recognize, info = prepare_engine(
                                base_engine,
                                ROOT / "tmp/research-independent/models",
                                ROOT / "tmp/research-independent/vision_ocr",
                            )
                            metadata["engine"]["crop_ocr"] = info
                        for region in regions:
                            crop = output / "current-crop.png"
                            im.crop(region["bbox_pixels"]).save(crop)
                            region["image_sha256"] = sha(crop)
                            try:
                                lines = recognize(crop)
                                left = region["bbox_pixels"][0]
                                for line in lines:
                                    line["bbox_pixels"][0] += left
                                    line["bbox_pixels"][2] += left
                                region["lines"] = lines
                                region["text"] = "\n".join(line["text"] for line in lines)
                            except Exception as error:
                                region.update(error=type(error).__name__, text="", lines=[])
                                row["error"] = "CropOcrFailure"
                            preview = output / "previews" / (row["id"] + f"-region-{region['index']}.png")
                            preview.parent.mkdir(exist_ok=True)
                            im.crop(region["bbox_pixels"]).resize(
                                (
                                    int((region["bbox_pixels"][2] - region["bbox_pixels"][0]) * 110 / 300),
                                    int(im.height * 110 / 300),
                                )
                            ).save(preview)
                    row["logical_regions"] = regions
                    row["lines"] = [line for r in regions for line in r["lines"]]
                    row["text"] = "\n".join(r["text"] for r in regions)
            row["layout"]["seconds"] = time.monotonic() - tick
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
            print(row["id"], decision["reason"], "error" if row.get("error") else "ok", flush=True)
    for temporary in ("current-page.png", "current-crop.png"):
        (output / temporary).unlink(missing_ok=True)
    metadata.update(state="completed", predictions_sha256=sha(output / "predictions.jsonl"))
    save(output / "manifest.json", metadata)


def run_analysis(corpus, runs, output, plan):
    policy = checked_plan(plan)
    if output.exists():
        raise ValueError("Output already exists")
    output.mkdir(parents=True)
    metadata = {
        "schema": "energo-layout-analysis/1",
        "created_at": v1.now(),
        "state": "running",
        "source_sha256": archive(output),
        "policy": policy,
        "policy_sha256": sha(plan),
        "corpus_sha256": sha(corpus / "manifest.json"),
        "protocol_sha256": sha(corpus / "protocol.json"),
        "runs": {},
    }
    predictions = []
    for path in runs:
        _, _, state, rows = v1.checked_run(corpus, path)
        engine = state["engine"]["engine"]
        if engine in metadata["runs"]:
            raise ValueError("Duplicate engine")
        metadata["runs"][engine] = {
            "path": str(path),
            "manifest_sha256": sha(path / "manifest.json"),
            "predictions_sha256": sha(path / "predictions.jsonl"),
        }
        groups = defaultdict(list)
        for row in rows:
            groups[row["document_id"]].append(row)
        for did, pages in groups.items():
            pages.sort(key=lambda p: p["page"])
            for method, fn in (("rules-v1", v1.analyze), ("rules-v2", analyze)):
                result = fn(pages)
                for name, item in result["fields"].items():
                    item["supported"] = (
                        supported(name, item, pages)
                        if method == "rules-v2"
                        else v1.evidence_supported(name, item, pages)
                    )
                predictions.append(
                    {
                        "document_id": did,
                        "engine": engine,
                        "method": method,
                        "ocr_failed": any(p.get("error") for p in pages),
                        **result,
                    }
                )
    save(output / "predictions.json", predictions)
    metadata.update(state="completed", predictions_sha256=sha(output / "predictions.json"))
    save(output / "manifest.json", metadata)


def evaluate(corpus, analysis, output):
    manifest, protocol, _ = load_corpus(corpus)
    if sha(corpus / "annotations.json") != protocol["annotations_sha256"]:
        raise ValueError("Annotations changed")
    meta = read(analysis / "manifest.json")
    if (
        meta["state"] != "completed"
        or meta["predictions_sha256"] != sha(analysis / "predictions.json")
        or meta["source_sha256"] != sha(analysis / "source.zip")
        or meta["protocol_sha256"] != sha(corpus / "protocol.json")
    ):
        raise ValueError("Analysis provenance mismatch")
    for info in meta["runs"].values():
        path = Path(info["path"])
        v1.checked_run(corpus, path)
        if (
            sha(path / "manifest.json") != info["manifest_sha256"]
            or sha(path / "predictions.jsonl") != info["predictions_sha256"]
        ):
            raise ValueError("OCR input changed")
    predictions = read(analysis / "predictions.json")
    expected = {
        (d["id"], e, m) for d in manifest["documents"] for e in meta["runs"] for m in ("rules-v1", "rules-v2")
    }
    if (
        len(predictions) != len(expected)
        or {(p["document_id"], p["engine"], p["method"]) for p in predictions} != expected
    ):
        raise ValueError("Incomplete prediction coverage")
    gold = {d["document_id"]: d for d in read(corpus / "annotations.json")["documents"]}
    if set(gold) != {d["id"] for d in manifest["documents"]}:
        raise ValueError("Incomplete gold coverage")
    summary, detail = defaultdict(Counter), []
    for p in predictions:
        for name in v1.FIELDS:
            target = gold[p["document_id"]]["fields"][name]
            item = p["fields"][name]
            if target["state"] in {"unreadable", "ambiguous"} and not p["ocr_failed"]:
                outcome = "correct_abstention" if item["state"] == "uncertain" else "wrong"
            else:
                outcome = v1.score(target, item, failed=p["ocr_failed"])
            key = p["engine"] + "/" + p["method"]
            summary[key][outcome] += 1
            detail.append(
                {
                    "document_id": p["document_id"],
                    "engine": p["engine"],
                    "method": p["method"],
                    "field": name,
                    "gold": target,
                    "prediction": item,
                    "outcome": outcome,
                }
            )
    if output.exists():
        raise ValueError("Output already exists")
    output.mkdir(parents=True)
    save(
        output / "evaluation.json",
        {
            "schema": "energo-layout-evaluation/1",
            "created_at": v1.now(),
            "source_sha256": archive(output),
            "analysis_manifest_sha256": sha(analysis / "manifest.json"),
            "annotations_sha256": sha(corpus / "annotations.json"),
            "corpus_sha256": sha(corpus / "manifest.json"),
            "summary": summary,
            "fields": detail,
        },
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("layout", "analyze", "evaluate"):
        p = sub.add_parser(action)
        p.add_argument("--corpus", type=Path, required=True)
        p.add_argument("--output", type=Path, required=True)
        if action != "evaluate":
            p.add_argument("--plan", type=Path, required=True)
        if action == "layout":
            p.add_argument("--baseline", type=Path, required=True)
            p.add_argument("--mode", choices=("order", "split"), required=True)
        elif action == "analyze":
            p.add_argument("--runs", nargs="+", type=Path, required=True)
        else:
            p.add_argument("--analysis", type=Path, required=True)
    args = vars(parser.parse_args())
    action = args.pop("action")
    {"layout": layout, "analyze": run_analysis, "evaluate": evaluate}[action](**args)
