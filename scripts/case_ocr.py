"""Auditable case-ID experiment; recognition and scoring are separate commands."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import ocr_benchmark as bench
import pymupdf
import pytesseract
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "energo-case-ocr/1"
POLICIES = ("tesseract-page", "tesseract-heading", "tesseract-heading-canonical",
            "selective-apple-crop", "selective-apple-page", "apple-page-canonical")
SETTINGS = {
    "dpi": 300, "heading_fraction": 0.35, "tesseract_languages": "rus+eng",
    "tesseract_page_psm": 3, "tesseract_heading_psm": 6,
    "repeat_heading": "first page only, primary text > 50 characters, same as production reader",
    "grammar": "arbitration А1..999-number/(19|20)yy; administrative АКПИyy-number or АПЛyy-number",
    "normalization": "whitespace and dash typography; optionally leading Latin A -> Cyrillic А only",
    "selection": "first-page administrative candidate in top 35% takes precedence; otherwise unique full-page candidate",
    "fallback": "only on first page when canonical heading baseline abstains; disagreements remain abstentions",
    "no_digit_repair": True, "api_calls": 0,
}
# No IGNORECASE, NFKC or digit repair: malformed strings must not become valid IDs.
CASE = re.compile(
    r"(?<![\w/\-])(?:[АA]\s*[0-9]{1,3}\s*[-–—]\s*[0-9]{1,8}\s*/\s*(?:19|20)[0-9]{2}"
    r"|[АA](?:КПИ|ПЛ)\s*[0-9]{2}\s*[-–—]\s*[0-9]{1,8})(?![\w/\-])"
)


def candidates(lines, canonical=False):
    result = []
    for line in lines:
        for match in CASE.finditer(line["text"]):
            raw = match[0]
            value = re.sub(r"\s+", "", raw).replace("–", "-").replace("—", "-")
            changes = []
            if value != raw:
                changes.append("spacing/dash typography")
            if canonical and value.startswith("A"):
                value = "А" + value[1:]
                changes.append("leading Latin A U+0041 -> Cyrillic А U+0410")
            result.append({"raw": raw, "value": value, "changes": changes,
                           "line": line["text"], "bbox_pixels": line.get("bbox_pixels"),
                           "source": line.get("source", "page")})
    return result


def resolve(lines, page, height, canonical=False):
    found = candidates(lines, canonical)
    heading = [c for c in found if c["bbox_pixels"] and c["bbox_pixels"][3] <= height * 0.35
               and re.match(r"[АA](?:КПИ|ПЛ)", c["value"])] if page == 1 else []
    selected = heading or found
    values = sorted({c["value"] for c in selected})
    return {"value": values[0] if len(values) == 1 else None,
            "status": "accepted" if len(values) == 1 else "conflict" if values else "missing",
            "scope": "administrative-heading" if heading else "page",
            "candidates": found, "considered_values": values}


def reconcile(base, alternate):
    """A second OCR may recover missing evidence, never silently overwrite disagreement."""
    if base["status"] == "accepted":
        return base | {"route": "baseline"}
    # A single reread cannot adjudicate two distinct, well-formed base candidates.
    if base["status"] == "conflict":
        return base | {"route": "review-conflict", "alternate": alternate}
    return alternate | {"route": "reread", "baseline": base}


def predictions(row):
    page, height = row["page"], row["height"]
    primary = row["observations"]["tesseract-page"]["lines"]
    combined = primary + row["observations"].get("tesseract-heading", {}).get("lines", [])
    plain = resolve(primary, page, height)
    heading = resolve(combined, page, height)
    base = resolve(combined, page, height, True)
    result = {"tesseract-page": plain, "tesseract-heading": heading,
              "tesseract-heading-canonical": base}
    for name, observation in (("selective-apple-crop", "apple-crop"),
                              ("selective-apple-page", "apple-page")):
        if row["trigger"]:
            alternate = resolve(row["observations"][observation]["lines"], page, height, True)
            result[name] = reconcile(base, alternate)
        else:
            result[name] = base | {"route": "baseline"}
    result["apple-page-canonical"] = resolve(row["observations"]["apple-page"]["lines"], page, height, True)
    return result


def observe(fn, source, image, height):
    start = time.monotonic()
    try:
        lines = fn(image)
        for line in lines:
            line["source"] = source
        return {"lines": lines, "seconds": time.monotonic() - start,
                "area_fraction": image.height / height}
    except Exception as error:
        return {"lines": [], "seconds": time.monotonic() - start,
                "area_fraction": image.height / height, "error": f"{type(error).__name__}: {error}"}


def run(corpus, output, vision_binary):
    manifest, protocol, documents = bench.load_corpus(corpus)
    for relative, expected in protocol.get("case_source_files", {}).items():
        if bench.sha(bench.checked_path(ROOT, relative)) != expected:
            raise ValueError("Case experiment code differs from frozen protocol")
    if output.exists():
        raise ValueError("Output exists; experiment runs are immutable")
    # Labels and publisher text layers are never opened by recognition.
    apple, apple_info = bench.prepare_engine("apple-vision", None, vision_binary)
    _, tess_info = bench.prepare_engine("tesseract", None, None)
    output.mkdir(parents=True)
    files = [Path(__file__), ROOT / "scripts/ocr_benchmark.py", ROOT / "scripts/vision_ocr.swift"]
    files += list((ROOT / "config").glob("requirements-ocr-*.txt"))
    with zipfile.ZipFile(output / "source.zip", "x", zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(ROOT))
    state = {"schema": SCHEMA, "state": "running", "started_at": datetime.now(timezone.utc).isoformat(),
             "corpus_sha256": bench.sha(corpus / "manifest.json"),
             "protocol_sha256": bench.sha(corpus / "protocol.json"), "protocol": protocol,
             "settings": SETTINGS, "engines": {"apple": apple_info, "tesseract": tess_info},
             "source_sha256": bench.sha(output / "source.zip"),
             "source_files": {str(p.relative_to(ROOT)): bench.sha(p) for p in files},
             "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
             "page_ids": [p["id"] for p in manifest["pages"]], "api_calls": 0}
    bench.save(output / "manifest.json", state)

    def apple_image(image):
        raster = output / "current.png"
        image.save(raster)
        return apple(raster)

    def heading_image(image):
        text = pytesseract.image_to_string(image, lang="rus+eng", config="--psm 6", timeout=45).strip()
        return [{"text": text, "bbox_pixels": [0, 0, image.width, image.height]}] if text else []

    with (output / "predictions.jsonl").open("x", encoding="utf-8") as stream:
        for page in manifest["pages"]:
            row = dict(page)
            doc = documents[page["document_id"]]
            # Rendering failures stop this run; no partial run can be scored as complete.
            with pymupdf.open(bench.checked_path(corpus, doc["path"])) as pdf:
                selected = pdf[page["page"] - 1]
                if selected.rect.width * selected.rect.height * (300 / 72) ** 2 > 50_000_000:
                    raise ValueError("Raster too large")
                pix = selected.get_pixmap(dpi=300, colorspace=pymupdf.csGRAY, alpha=False)
                image = Image.frombytes("L", (pix.width, pix.height), pix.samples)
            raster = output / "current.png"
            image.save(raster)
            row.update(width=image.width, height=image.height, image_sha256=bench.sha(raster), observations={})
            observed = row["observations"]
            observed["tesseract-page"] = observe(bench.tesseract_lines, "page", image, image.height)
            primary = observed["tesseract-page"]["lines"]
            crop = image.crop((0, 0, image.width, int(image.height * SETTINGS["heading_fraction"])))
            if page["page"] == 1 and len("\n".join(line["text"] for line in primary).strip()) > 50:
                observed["tesseract-heading"] = observe(heading_image, "heading", crop, image.height)
            combined = primary + observed.get("tesseract-heading", {}).get("lines", [])
            base = resolve(combined, page["page"], image.height, True)
            row["trigger"] = page["page"] == 1 and base["status"] != "accepted"
            if row["trigger"]:
                observed["apple-crop"] = observe(apple_image, "apple-crop", crop, image.height)
            # Unconditional full-page Apple is a comparator; selective costs use it only on triggers.
            observed["apple-page"] = observe(apple_image, "apple-page", image, image.height)
            row["policies"] = predictions(row)
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            stream.flush()
            print(page["id"], "fallback" if row["trigger"] else "baseline", flush=True)
    (output / "current.png").unlink(missing_ok=True)
    state.update(state="completed", predictions_sha256=bench.sha(output / "predictions.jsonl"))
    bench.save(output / "manifest.json", state)
    return state


def policy_cost(row, name):
    used = ["tesseract-page"]
    if name != "tesseract-page" and "tesseract-heading" in row["observations"]:
        used.append("tesseract-heading")
    if name == "apple-page-canonical":
        used = ["apple-page"]
    elif row["trigger"] and name.startswith("selective-"):
        used.append("apple-crop" if name.endswith("crop") else "apple-page")
    selected = [row["observations"][key] for key in used]
    return {"calls": len(used), "apple_calls": sum(key.startswith("apple") for key in used),
            "seconds": sum(o["seconds"] for o in selected),
            "page_equivalents": sum(o["area_fraction"] for o in selected),
            "failed_calls": sum("error" in o for o in selected)}


def evaluate(corpus, run_path, output):
    manifest, protocol, _ = bench.load_corpus(corpus)
    annotation, labels = bench.load_annotations(corpus, manifest, protocol)
    state = bench.read(run_path / "manifest.json")
    if state.get("schema") != SCHEMA or state.get("state") != "completed":
        raise ValueError("Incomplete or unsupported run")
    for key, path in (("corpus_sha256", corpus / "manifest.json"),
                      ("protocol_sha256", corpus / "protocol.json"),
                      ("source_sha256", run_path / "source.zip"),
                      ("predictions_sha256", run_path / "predictions.jsonl")):
        if state[key] != bench.sha(path):
            raise ValueError(f"Hash mismatch: {key}")
    rows = [json.loads(line) for line in (run_path / "predictions.jsonl").read_text().splitlines()]
    if [r["id"] for r in rows] != [p["id"] for p in manifest["pages"]] or state["page_ids"] != [r["id"] for r in rows]:
        raise ValueError("Prediction coverage/order mismatch")
    scored = []
    for row, page in zip(rows, manifest["pages"]):
        if any(row[k] != v for k, v in page.items()):
            raise ValueError("Prediction metadata mismatch")
        if set(row["policies"]) != set(POLICIES):
            raise ValueError("Policy coverage mismatch")
        field = next(f for f in labels[row["id"]]["fields"] if f["field"] == "case_number")
        scores = {}
        for name, pred in row["policies"].items():
            value = pred["value"]
            status = field["state"]
            cost = policy_cost(row, name)
            outcome = ("correct" if value == field["value"] else "abstained" if value is None else "wrong") if status == "present" else (
                "correct-absence" if value is None else "false-positive") if status == "absent" else "unscored"
            if value is None and cost["failed_calls"] and status in {"present", "absent"}:
                outcome = "failed"
            scores[name] = {"outcome": outcome, "value": value, "status": pred["status"],
                            "cost": cost}
        scored.append({"id": row["id"], "document_id": row["document_id"], "stratum": row["stratum"],
                       "expected": field, "trigger": row["trigger"], "policies": scores})

    def summary(selected, name):
        outcomes = [r["policies"][name]["outcome"] for r in selected]
        costs = [r["policies"][name]["cost"] for r in selected]
        regressions = [r["id"] for r in selected
                       if r["policies"]["tesseract-heading"]["outcome"] in {"correct", "correct-absence"}
                       and r["policies"][name]["outcome"] not in {"correct", "correct-absence"}]
        return {"pages": len(selected), "present": sum(r["expected"]["state"] == "present" for r in selected),
                **{key: outcomes.count(key) for key in ("correct", "abstained", "wrong", "correct-absence", "false-positive", "failed", "unscored")},
                "regressions_vs_heading": regressions,
                **{key: sum(c[key] for c in costs) for key in ("calls", "apple_calls", "seconds", "page_equivalents", "failed_calls")}}

    report = {"schema": "energo-case-evaluation/1", "run": state,
              "annotations_sha256": bench.sha(corpus / "annotations.json"),
              "human_review": annotation["human_review"], "reference_provenance": annotation["provenance"],
              "evaluator_sha256": bench.sha(__file__), "pages": scored,
              "summary": {name: summary(scored, name) for name in POLICIES},
              "strata": {stratum: {name: summary([r for r in scored if r["stratum"] == stratum], name)
                                   for name in POLICIES} for stratum in sorted({r["stratum"] for r in scored})}}
    output.mkdir(parents=True, exist_ok=False)
    with zipfile.ZipFile(output / "evaluator-source.zip", "x", zipfile.ZIP_DEFLATED) as archive:
        for path in (Path(__file__), ROOT / "scripts/ocr_benchmark.py"):
            archive.write(path, path.relative_to(ROOT))
    report["evaluator_archive_sha256"] = bench.sha(output / "evaluator-source.zip")
    bench.save(output / "evaluation.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "evaluate"))
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--run", type=Path)
    parser.add_argument("--vision-binary", type=Path, default=ROOT / "tmp/research-independent/vision_ocr")
    args = parser.parse_args()
    if args.action == "run":
        run(args.corpus, args.output, args.vision_binary)
    else:
        if args.run is None:
            parser.error("evaluate requires --run")
        print(json.dumps(evaluate(args.corpus, args.run, args.output)["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
