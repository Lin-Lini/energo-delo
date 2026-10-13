"""Local, reproducible OCR experiments and paired comparisons. No API calls or mail."""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import importlib.metadata
import json
import multiprocessing
import platform
import subprocess
import sys
import time
import zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402
import pytesseract  # noqa: E402
from app.config import Settings  # noqa: E402
from app.domain import PageText  # noqa: E402
from app.pdf_reader import CACHE_VERSION, OcrOptions, ocr_cache_path, read_pdf  # noqa: E402
from app.workflow import DocumentWorkflow  # noqa: E402

from scripts.evaluate import (  # noqa: E402
    FILE_FIELDS,
    MONEY_FIELDS,
    empty,
    evaluate_classification,
    evaluate_group,
    evaluate_triage,
    exact_value,
    normalized_value,
    read_csv,
)
from scripts.research_report import write_comparison_html  # noqa: E402

SCHEMA = "energo-research/1"
PROFILES = {
    "baseline": OcrOptions(),
    "psm6": OcrOptions(psm=6),
    "no-heading": OcrOptions(repeat_heading=False),
    "autocontrast": OcrOptions(autocontrast=True),
    "dpi200": OcrOptions(dpi=200),
}
CRITICAL_FIELDS = MONEY_FIELDS | {
    "фио",
    "фамилия",
    "имя",
    "отчетство",
    "DbtrName",
    "инн",
    "снилс",
    "паспорт",
    "дело_номер",
    "дело_дата",
    "IdDocNo",
    "IdDocDate",
    "IdDeloNo",
    "IdDeloDate",
    "DocDate",
}


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def dataset_inputs(root=ROOT, includes=()) -> list[dict]:
    corpus = root / "data/raw/courts_anonymized"
    pairs = [
        (p.relative_to(corpus).as_posix(), p)
        for p in sorted(corpus.rglob("*"))
        if p.suffix.lower() in {".pdf", ".xml"}
    ]
    pairs += [("legal_acts/" + p.name, p) for p in sorted((root / "data/legal_acts").glob("*.pdf"))]
    entries = []
    for name, path in pairs:
        if includes and not any(fnmatch.fnmatchcase(name, pattern) for pattern in includes):
            continue
        # These are known representation pairs, not independently adjudicated case groups.
        group = str(Path(name).with_suffix("")) if name.startswith("fssp/") else name
        entries.append(
            {
                "file": name,
                "path": path.relative_to(root).as_posix(),
                "sha256": file_hash(path),
                "group_id": group,
                "split": "development",
            }
        )
    if not entries:
        raise ValueError("No matching documents. Check --include and corpus paths.")
    return entries


def validate_manifest(entries: list[dict]):
    names, groups, hashes = set(), {}, {}
    for entry in entries:
        if entry["file"] in names:
            raise ValueError("Duplicate document ID: " + entry["file"])
        names.add(entry["file"])
        for key, index in ((entry["group_id"], groups), (entry["sha256"], hashes)):
            if key in index and index[key] != entry["split"]:
                raise ValueError("Related or identical documents cross dataset splits")
            index[key] = entry["split"]


def source_snapshot(root=ROOT):
    def git(*args):
        result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
        return result.stdout.strip() if result.returncode == 0 else "unavailable"

    paths = sorted(set(root.glob("backend/**/*.py")) | set(root.glob("scripts/**/*.py")))
    paths += [p for p in (root / "pyproject.toml", root / "uv.lock") if p.exists()]
    hashes = {p.relative_to(root).as_posix(): file_hash(p) for p in paths}
    return {
        "commit": git("rev-parse", "HEAD"),
        "dirty": bool(git("status", "--porcelain")),
        "source_sha256": digest(hashes),
        "files": hashes,
    }


def archive_source(output: Path, source: dict, root=ROOT):
    """Save the measured source, including uncommitted code, without local secrets."""
    path = output / "source.zip"
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, expected_hash in source.get("files", {}).items():
            data = (root / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != expected_hash:
                raise ValueError("Source changed while taking the run snapshot")
            archive.writestr(name, data)
    return file_hash(path)


def engine_snapshot():
    result = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, check=True)
    listing = result.stdout + result.stderr
    # Tesseract prints its resolved traineddata directory on the first line.
    import re

    match = re.search(r'"([^"]+)"', listing)
    traineddata = {}
    for language in ("rus", "eng"):
        path = Path(match[1]) / (language + ".traineddata") if match else None
        if path is None or not path.is_file():
            raise ValueError("Cannot fingerprint Tesseract language data: " + language)
        traineddata[language] = file_hash(path)
    return {
        "reader_version": CACHE_VERSION,
        "reader_sha256": file_hash(ROOT / "backend/app/pdf_reader.py"),
        "tesseract": str(pytesseract.get_tesseract_version()),
        "traineddata": traineddata,
        "packages": {
            name: importlib.metadata.version(name)
            for name in ("pymupdf", "pytesseract", "pillow", "pydantic")
        },
    }


def load_transcripts(path: Path, entries: list[dict], root=ROOT) -> dict:
    """An explicit counterfactual input, never silently a substitute for OCR ground truth."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("provenance") not in {"human-corrected", "synthetic", "unverified-machine-text"}:
        raise ValueError("Transcripts need an explicit provenance")
    selected = {entry["file"]: entry for entry in entries if entry["path"].lower().endswith(".pdf")}
    documents = data.get("documents", [])
    if len(documents) != len(selected) or {d["file"] for d in documents} != set(selected):
        raise ValueError("Transcripts must cover exactly the selected PDFs, without duplicates")
    output = {}
    for document in documents:
        entry = selected[document["file"]]
        if document["sha256"] != entry["sha256"]:
            raise ValueError("Transcript source hash mismatch: " + entry["file"])
        with pymupdf.open(root / entry["path"]) as pdf:
            numbers = list(range(1, len(pdf) + 1))
        pages = [
            PageText(number=p["number"], text=p["text"], method="text", confidence=None)
            for p in document["pages"]
        ]
        if [p.number for p in pages] != numbers:
            raise ValueError("Transcript pages must match the entire PDF in order")
        output[entry["file"]] = [p.model_dump() for p in pages]
    return {"provenance": data["provenance"], "sha256": file_hash(path), "pages": output}


def infer_entry(entry, *, root, options, force_ocr, cache, transcripts):
    path = root / entry["path"]
    record = {key: entry[key] for key in ("file", "sha256", "group_id", "split")}
    started = time.perf_counter()
    try:
        if file_hash(path) != entry["sha256"]:
            raise ValueError("Input changed after manifest creation")
        selected = OcrOptions.model_validate(options)
        cached = ocr_cache_path(path, cache, force_ocr, selected)
        record["cache_present_before"] = bool(cached and cached.exists()) if path.suffix == ".pdf" else None
        if entry["file"] in transcripts:

            def reader(_path, _cache):
                return [PageText.model_validate(p) for p in transcripts[entry["file"]]]

            record["cache_present_before"] = None
        else:
            reader = partial(read_pdf, force_ocr=force_ocr, options=selected)
        config = Settings(model_provider="local", model_name="local-rules", auto_mail=False, cache_dir=cache)
        # Neutral filenames prevent routing based on the dataset directory or file ID.
        record["result"] = (
            DocumentWorkflow(config, pdf_reader=reader)
            .run(path, "uploaded" + path.suffix.lower())
            .model_dump(mode="json")
        )
    except Exception as error:
        record["error"] = f"{type(error).__name__}: {error}"
    record["elapsed_seconds"] = round(time.perf_counter() - started, 4)
    return record


def evaluate_predictions(entries, root=ROOT):
    """Only called after all predictions have been durably saved."""
    selected = {e["file"] for e in entries}
    records = {e["file"]: e["result"] for e in entries if "result" in e}
    corpus = root / "data/raw/courts_anonymized"
    legal = root / "data/legal_acts"
    label_paths = [corpus / "labels/ocr.csv", corpus / "labels/xml.csv", legal / "Фразы и примеры.csv"]
    references = {p.relative_to(root).as_posix(): file_hash(p) for p in label_paths}
    ocr = read_csv(label_paths[0])
    xml = read_csv(label_paths[1])
    paired = [r | {"FileName": str(Path(r["FileName"]).with_suffix(".pdf"))} for r in xml]
    groups, cells = {}, []
    for group, rows, column in (
        ("ocr", ocr, "Файл"),
        ("xml", xml, "FileName"),
        ("fssp_pdf_paired", paired, "FileName"),
    ):
        rows = [r for r in rows if r[column] in selected]
        if not rows:
            continue
        groups[group], _ = evaluate_group(rows, records, group, column)
        for row in rows:
            filename = row[column]
            for field, expected in row.items():
                if field in FILE_FIELDS:
                    continue
                actual = records.get(filename, {}).get("fields", {}).get(field) or {}
                value = actual.get("value")
                available = filename in records
                correct = available and normalized_value(field, expected) == normalized_value(field, value)
                category = (
                    "processing_error"
                    if not available
                    else "correct"
                    if correct
                    else "missing"
                    if empty(value) and not empty(expected)
                    else "unexpected"
                    if empty(expected)
                    else "value_mismatch"
                )
                cells.append(
                    {
                        "file": filename,
                        "group": group,
                        "field": field,
                        "expected": expected if not empty(expected) else None,
                        "actual": value,
                        "correct": correct,
                        "critical": field in CRITICAL_FIELDS,
                        "category": category,
                        "evidence": actual.get("evidence", {}),
                        "status": actual.get("status", "missing"),
                    }
                )
    expected_types = {
        r["Файл"]: "court_order" if r["тип документа"].startswith("приказ") else "execution_writ"
        for r in ocr
        if r["Файл"] in selected
    }
    expected_types.update({name: "fssp" for name in selected if name.startswith("fssp/")})
    expected_types.update({name: "legal_act" for name in selected if name.startswith("legal_acts/")})
    markers = read_csv(label_paths[2], delimiter=";")
    positive = {
        "legal_acts/" + r["Пример судебного акта"]: int(r["Номер фразы"])
        for r in markers
        if "legal_acts/" + r["Пример судебного акта"] in selected
    }
    negative = [name for name in selected if name.endswith(".pdf") and not name.startswith("legal_acts/")]
    return {
        "reference_sha256": digest(references),
        "reference_files": references,
        "groups": groups,
        "cells": cells,
        "classification": evaluate_classification(expected_types, records),
        "triage": evaluate_triage(positive, negative, records),
        "error_categories": dict(Counter(c["category"] for c in cells if not c["correct"])),
        "critical_errors": sum(c["critical"] and not c["correct"] for c in cells),
        "limitations": [
            "Development data used to design the rules; not an independent test.",
            "FSSP PDF references come from paired XML, not independent PDF annotation.",
            "Error categories describe observations, not adjudicated root causes.",
            "Legal marker examples are not exhaustive event annotation.",
        ],
    }


def run_experiment(
    output,
    profile="baseline",
    includes=(),
    workers=1,
    cache=None,
    force_ocr=False,
    transcript_path=None,
    root=ROOT,
):
    if workers not in {1, 2, 3, 4}:
        raise ValueError("Use between one and four workers")
    if transcript_path and (force_ocr or profile != "baseline"):
        raise ValueError("Transcript inputs bypass OCR; do not combine them with OCR variants")
    inputs = dataset_inputs(root, includes)
    validate_manifest(inputs)
    engine = engine_snapshot()
    engine_id = digest(engine)
    cache = (cache or root / "tmp/research/cache") / engine_id[:20]
    options = PROFILES[profile].model_dump()
    transcripts = load_transcripts(transcript_path, inputs, root) if transcript_path else None
    settings = {
        "profile": profile,
        "ocr": options,
        "force_ocr": force_ocr,
        "workers": workers,
        "analysis": "local-rules",
        "transcripts": {k: v for k, v in transcripts.items() if k != "pages"} if transcripts else None,
    }
    output.mkdir(parents=True, exist_ok=False)
    manifest = {
        "schema": SCHEMA,
        "state": "running",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset_sha256": digest(inputs),
        "config_sha256": digest(settings),
        "settings": settings,
        "inputs": inputs,
        "source": source_snapshot(root),
        "engine": engine,
        "platform": {
            "system": platform.system(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "grouping": "PDF/XML pairs known; other cross-document case links are unverified",
    }
    manifest["source_archive_sha256"] = archive_source(output, manifest["source"], root)
    write_json(output / "manifest.json", manifest)
    task = partial(
        infer_entry,
        root=root,
        options=options,
        force_ocr=force_ocr,
        cache=cache,
        transcripts=transcripts["pages"] if transcripts else {},
    )
    started = time.perf_counter()
    predictions = []
    pool = None
    try:
        if workers > 1:
            pool = ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn"))
            iterator = pool.map(task, inputs, chunksize=1)
        else:
            iterator = map(task, inputs)
        with (output / "predictions.jsonl").open("x", encoding="utf-8") as handle:
            for entry in iterator:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
                handle.flush()
                predictions.append(entry)
                print(
                    f"[{len(predictions)}/{len(inputs)}] {entry['file']} "
                    f"{'ERROR' if 'error' in entry else 'ok'}",
                    flush=True,
                )
        inference_seconds = round(time.perf_counter() - started, 4)
        report = evaluate_predictions(predictions, root)
        report["inference"] = {
            "documents": len(inputs),
            "succeeded": sum("result" in p for p in predictions),
            "failed": sum("error" in p for p in predictions),
            "seconds": inference_seconds,
            "api_calls": 0,
            "timing": "Single run; see per-document cache presence.",
        }
        write_json(output / "evaluation.json", report)
        manifest.update(state="completed", finished_at=datetime.now(timezone.utc).isoformat())
        manifest["artifacts"] = {
            name: file_hash(output / name) for name in ("predictions.jsonl", "evaluation.json")
        }
        write_json(output / "manifest.json", manifest)
        return report
    except BaseException:
        manifest["state"] = "interrupted"
        write_json(output / "manifest.json", manifest)
        raise
    finally:
        if pool:
            pool.shutdown(wait=True, cancel_futures=True)


def load_run(path):
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema") != SCHEMA or manifest.get("state") != "completed":
        raise ValueError("Only completed research runs of the same schema can be compared")
    validate_manifest(manifest["inputs"])
    if digest(manifest["inputs"]) != manifest["dataset_sha256"]:
        raise ValueError("Manifest input fingerprint mismatch")
    for name in ("predictions.jsonl", "evaluation.json"):
        if file_hash(path / name) != manifest["artifacts"][name]:
            raise ValueError("Modified run artifact: " + name)
    if (
        manifest.get("source_archive_sha256")
        and file_hash(path / "source.zip") != manifest["source_archive_sha256"]
    ):
        raise ValueError("Modified source archive")
    evaluation = json.loads((path / "evaluation.json").read_text(encoding="utf-8"))
    predictions = [json.loads(line) for line in (path / "predictions.jsonl").read_text().splitlines()]
    expected = {e["file"]: e["sha256"] for e in manifest["inputs"]}
    if len(predictions) != len(expected) or {p["file"]: p["sha256"] for p in predictions} != expected:
        raise ValueError("Missing, duplicate, or changed predictions")
    return manifest, evaluation, predictions


def compare_runs(before_path: Path, after_path: Path, output: Path):
    before_meta, before, before_predictions = load_run(before_path)
    after_meta, after, after_predictions = load_run(after_path)
    if before_meta["dataset_sha256"] != after_meta["dataset_sha256"]:
        raise ValueError("Cannot compare different input documents, hashes, groups, or splits")
    if before["reference_sha256"] != after["reference_sha256"]:
        raise ValueError("Cannot compare runs with different reference labels")

    def key(cell):
        return cell["file"], cell["group"], cell["field"]

    old = {key(c): c for c in before["cells"]}
    new = {key(c): c for c in after["cells"]}
    if old.keys() != new.keys():
        raise ValueError("Cannot compare different field inventories")
    changes = []
    for cell_key in sorted(old):
        a, b = old[cell_key], new[cell_key]
        if (a["correct"], exact_value(a["field"], a["actual"]), a["status"]) == (
            b["correct"],
            exact_value(b["field"], b["actual"]),
            b["status"],
        ):
            continue
        transition = (
            "fixed"
            if not a["correct"] and b["correct"]
            else ("regressed" if a["correct"] and not b["correct"] else "changed")
        )
        changes.append(
            {
                "file": a["file"],
                "field": a["field"],
                "group": a["group"],
                "expected": a["expected"],
                "critical": a["critical"],
                "transition": transition,
                "before": a,
                "after": b,
            }
        )
    old_results = {p["file"]: p for p in before_predictions}
    document_changes = []
    for b in after_predictions:
        a = old_results[b["file"]]
        ra, rb = a.get("result", {}), b.get("result", {})
        changed = [
            name for name in ("document_type", "needs_lawyer", "markers") if ra.get(name) != rb.get(name)
        ]
        text_changed = [p.get("text") for p in ra.get("pages", [])] != [
            p.get("text") for p in rb.get("pages", [])
        ]
        if changed or text_changed or a.get("error") != b.get("error"):
            document_changes.append(
                {
                    "file": b["file"],
                    "changed_outputs": changed,
                    "text_changed": text_changed,
                    "before_error": a.get("error"),
                    "after_error": b.get("error"),
                }
            )
    counts = Counter(c["transition"] for c in changes)
    result = {
        "schema": SCHEMA,
        "before": before_meta["settings"],
        "after": after_meta["settings"],
        "dataset_sha256": before_meta["dataset_sha256"],
        "documents": len(before_meta["inputs"]),
        "run_fingerprints": {
            "before": file_hash(before_path / "manifest.json"),
            "after": file_hash(after_path / "manifest.json"),
        },
        "summary": {
            "fixed": counts["fixed"],
            "regressed": counts["regressed"],
            "changed": counts["changed"],
            "critical_regressions": sum(c["critical"] and c["transition"] == "regressed" for c in changes),
        },
        "groups": {"before": before["groups"], "after": after["groups"]},
        "inference": {"before": before["inference"], "after": after["inference"]},
        "classification": {"before": before["classification"], "after": after["classification"]},
        "triage": {"before": before["triage"], "after": after["triage"]},
        "changes": changes,
        "document_changes": document_changes,
        "limitations": before["limitations"],
    }
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / "comparison.json", result)
    write_comparison_html(output / "comparison.html", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Run local rules with a declared OCR profile")
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--profile", choices=PROFILES, default="baseline")
    run.add_argument("--include", action="append", default=[], help="Repeatable corpus-relative glob")
    run.add_argument("--workers", type=int, choices=(1, 2, 3, 4), default=1)
    run.add_argument("--cache-dir", type=Path)
    run.add_argument("--force-ocr", action="store_true")
    run.add_argument("--transcripts", type=Path, help="Explicit counterfactual page text with source hashes")
    compare = commands.add_parser("compare", help="Verify and compare two complete compatible runs")
    compare.add_argument("--before", type=Path, required=True)
    compare.add_argument("--after", type=Path, required=True)
    compare.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "run":
        result = run_experiment(
            args.output,
            args.profile,
            args.include,
            args.workers,
            args.cache_dir,
            args.force_ocr,
            args.transcripts,
        )
        print(json.dumps(result["inference"], ensure_ascii=False))
        return int(result["inference"]["failed"] > 0)
    result = compare_runs(args.before, args.after, args.output)
    print(json.dumps(result["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
