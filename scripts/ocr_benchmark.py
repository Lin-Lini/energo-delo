"""Frozen page OCR benchmark. Recognition never opens reference text or annotations."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import platform
import re
import statistics
import subprocess
import time
import unicodedata
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pymupdf
import pytesseract
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ENGINES = ("tesseract", "easyocr", "apple-vision")
SCHEMA = "energo-page-ocr-run/1"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def checked_path(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Corpus path escapes its root")
    return path


def load_corpus(root):
    manifest = read(root / "manifest.json")
    protocol = read(root / "protocol.json")
    if manifest.get("schema") != "energo-ocr-corpus/1":
        raise ValueError("Unsupported corpus")
    if sha(root / "manifest.json") != protocol["corpus_sha256"]:
        raise ValueError("Corpus changed after protocol freeze")
    documents = {}
    groups, hashes = {}, {}
    for doc in manifest["documents"]:
        if doc["id"] in documents:
            raise ValueError("Duplicate document")
        path = checked_path(root, doc["path"])
        if sha(path) != doc["sha256"]:
            raise ValueError("Document hash mismatch")
        for key, index in ((doc["group_id"], groups), (doc["sha256"], hashes)):
            if key in index and index[key] != doc["split"]:
                raise ValueError("Related documents cross splits")
            index[key] = doc["split"]
        with pymupdf.open(path) as pdf:
            if len(pdf) != doc["pages"]:
                raise ValueError("Document page count changed")
        documents[doc["id"]] = doc
    ids, pairs = set(), set()
    for page in manifest["pages"]:
        doc = documents[page["document_id"]]
        pair = (page["document_id"], page["page"])
        if page["id"] in ids or pair in pairs:
            raise ValueError("Duplicate page")
        if not 1 <= page["page"] <= doc["pages"]:
            raise ValueError("Page out of range")
        if any(page[key] != doc[key] for key in ("group_id", "split", "stratum")):
            raise ValueError("Page group/split/stratum disagrees with document")
        ids.add(page["id"])
        pairs.add(pair)
    if not ids:
        raise ValueError("Empty corpus")
    if manifest["render"] != {"dpi": 300, "colorspace": "gray", "alpha": False}:
        raise ValueError("This protocol requires identical 300 dpi gray renders")
    return manifest, protocol, documents


def load_annotations(root, manifest, protocol):
    if sha(root / "annotations.json") != protocol["annotations_sha256"]:
        raise ValueError("Annotations changed after protocol freeze")
    data = read(root / "annotations.json")
    if data.get("schema") != "energo-ocr-annotations/1":
        raise ValueError("Unsupported annotations")
    labels = {p["id"]: p for p in data["pages"]}
    if len(labels) != len(data["pages"]) or set(labels) != {p["id"] for p in manifest["pages"]}:
        raise ValueError("Annotation coverage mismatch")
    for label in labels.values():
        path = checked_path(root, label["reference"])
        if sha(path) != label["reference_sha256"]:
            raise ValueError("Reference text changed")
        label["text"] = path.read_text(encoding="utf-8")
        if not normalize(label["text"]):
            raise ValueError("Empty reference")
        for field in label["fields"]:
            if field["state"] not in {"present", "absent", "unreadable", "ambiguous"}:
                raise ValueError("Unknown field state")
            if field["state"] == "present":
                if not field.get("surface") or not field.get("quote"):
                    raise ValueError("Present field requires surface and quote")
                if not contains_value(label["text"], field["surface"]):
                    raise ValueError("Field surface missing from reference")
                if normalize(field["quote"]) not in normalize(label["text"]):
                    raise ValueError("Field quote missing from reference")
    return data, labels


def normalize(text):
    # Typography-only normalization: preserve letter case, ё, digits and punctuation.
    text = unicodedata.normalize("NFKC", text).replace("\u00ad", "")
    text = text.translate(str.maketrans({"«": '"', "»": '"', "“": '"', "”": '"', "–": "-", "—": "-"}))
    return " ".join(text.split())


def distance(a, b):
    """Exact unit-cost Levenshtein using bit vectors, for characters or token lists."""
    if not a:
        return len(b)
    masks = {}
    for i, item in enumerate(a):
        masks[item] = masks.get(item, 0) | (1 << i)
    positive, negative, score, last = ~0, 0, len(a), 1 << (len(a) - 1)
    for item in b:
        equal = masks.get(item, 0)
        diagonal = (((equal & positive) + positive) ^ positive) | equal | negative
        horizontal_positive = negative | ~(diagonal | positive)
        horizontal_negative = positive & diagonal
        score += bool(horizontal_positive & last) - bool(horizontal_negative & last)
        horizontal_positive = (horizontal_positive << 1) | 1
        horizontal_negative <<= 1
        positive = horizontal_negative | ~(diagonal | horizontal_positive)
        negative = diagonal & horizontal_positive
    return score


def contains_value(text, value):
    # Ignore spacing only; do not convert Latin A to Cyrillic А or repair digits.
    # NFKC expands № to letters "No"; retain the original symbol's token boundary.
    text, value = normalize(text.replace("№", "№ ")), normalize(value).replace(" ", "")
    pattern = r"\s*".join(re.escape(char) for char in value)
    return bool(value and re.search(r"(?<!\w)" + pattern + r"(?!\w)", text))


def page_metrics(reference, hypothesis):
    ref, hyp = normalize(reference), normalize(hypothesis)
    result = {}
    for name, left, right in (
        ("cer", ref, hyp), ("wer", ref.split(), hyp.split()),
        ("compact_cer", ref.replace(" ", ""), hyp.replace(" ", "")),
        ("digit_error_rate", re.findall(r"\d", ref), re.findall(r"\d", hyp)),
    ):
        errors = distance(left, right)
        result[name] = {"errors": errors, "reference_units": len(left),
                        "rate": errors / len(left) if left else None}
    return result


def tesseract_lines(image):
    data = pytesseract.image_to_data(image, lang="rus+eng", config="--psm 3",
                                     output_type=pytesseract.Output.DICT, timeout=120)
    groups = defaultdict(list)
    for i, word in enumerate(data["text"]):
        if word.strip():
            groups[(data["block_num"][i], data["par_num"][i], data["line_num"][i])].append(i)
    lines = []
    for indices in groups.values():
        boxes = [(data["left"][i], data["top"][i], data["left"][i] + data["width"][i],
                  data["top"][i] + data["height"][i]) for i in indices]
        lines.append({"text": " ".join(data["text"][i] for i in indices),
                      "confidence": statistics.mean(float(data["conf"][i]) / 100 for i in indices),
                      "bbox_pixels": [min(b[0] for b in boxes), min(b[1] for b in boxes),
                                      max(b[2] for b in boxes), max(b[3] for b in boxes)]})
    return lines


def prepare_engine(engine, models, vision_binary):
    versions = {name: importlib.metadata.version(name) for name in ("pymupdf", "pillow", "pytesseract")}
    info = {"engine": engine, "packages": versions}
    if engine == "tesseract":
        listing = subprocess.check_output(["tesseract", "--list-langs"], text=True)
        directory = re.search(r'"([^"]+)"', listing)
        if not directory:
            raise ValueError("Cannot locate traineddata")
        info.update(version=str(pytesseract.get_tesseract_version()),
                    weights={lang: sha(Path(directory[1]) / (lang + ".traineddata")) for lang in ("rus", "eng")},
                    settings={"lang": "rus+eng", "psm": 3, "repeat_heading": False})
        return lambda path: tesseract_lines(Image.open(path)), info
    if engine == "easyocr":
        import easyocr
        import torch

        torch.set_num_threads(4)
        if importlib.metadata.version("easyocr") != "1.7.2":
            raise ValueError("Frozen profile requires EasyOCR 1.7.2")
        reader = easyocr.Reader(["ru", "en"], gpu=False, model_storage_directory=str(models),
                                download_enabled=False, verbose=False)
        info.update(settings={"lang": ["ru", "en"], "gpu": False, "threads": 4,
                              "decoder": "greedy", "canvas_size": 2560, "mag_ratio": 1,
                              "paragraph": False, "batch_size": 1},
                    weights={name: sha(models / name) for name in ("craft_mlt_25k.pth", "cyrillic_g2.pth")})
        versions.update({name: importlib.metadata.version(name) for name in
                         ("easyocr", "torch", "torchvision", "numpy", "opencv-python-headless")})

        def recognize(path):
            rows = reader.readtext(str(path), decoder="greedy", canvas_size=2560, mag_ratio=1,
                                   paragraph=False, batch_size=1, workers=0)
            return [{"text": text, "confidence": float(confidence),
                     "bbox_pixels": [float(min(p[0] for p in box)), float(min(p[1] for p in box)),
                                     float(max(p[0] for p in box)), float(max(p[1] for p in box))]}
                    for box, text, confidence in rows]
        return recognize, info
    info.update(binary_sha256=sha(vision_binary),
                source_sha256=sha(ROOT / "scripts/vision_ocr.swift"),
                settings={"revision": 3, "level": "accurate", "languages": ["ru-RU", "en-US"],
                          "language_correction": True},
                os_build=subprocess.check_output(["sw_vers"], text=True))

    def recognize(path):
        result = subprocess.run([str(vision_binary.resolve()), str(path.resolve())], check=True,
                                capture_output=True, text=True, timeout=120)
        response = json.loads(result.stdout)
        if response["revision"] != 3 or "ru-RU" not in response["supported_languages"]:
            raise ValueError("Unexpected Apple recognition profile")
        return response["lines"]
    return recognize, info


def run(corpus, output, engine, models, vision_binary):
    manifest, protocol, documents = load_corpus(corpus)
    if output.exists():
        raise ValueError("Output already exists; runs are immutable")
    started = time.monotonic()
    recognize, engine_info = prepare_engine(engine, models, vision_binary)
    setup_seconds = time.monotonic() - started
    output.mkdir(parents=True)
    files = [ROOT / "scripts/ocr_benchmark.py", ROOT / "scripts/vision_ocr.swift"]
    files += list((ROOT / "config").glob("requirements-ocr-*.txt"))
    with zipfile.ZipFile(output / "source.zip", "x", zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(ROOT))
    state = {"schema": SCHEMA, "state": "running", "started_at": datetime.now(timezone.utc).isoformat(),
             "engine": engine_info, "setup_seconds": setup_seconds, "protocol": protocol,
             "protocol_sha256": sha(corpus / "protocol.json"), "corpus_sha256": sha(corpus / "manifest.json"),
             "python": platform.python_version(), "platform": platform.platform(),
             "source_sha256": sha(output / "source.zip"),
             "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
             "source_files": {str(p.relative_to(ROOT)): sha(p) for p in files},
             "coordinate_system": "pixels, top-left origin; [x0,y0,x1,y1]",
             "page_ids": [p["id"] for p in manifest["pages"]], "api_calls": 0}
    save(output / "manifest.json", state)
    with (output / "predictions.jsonl").open("x", encoding="utf-8") as stream:
        for page in manifest["pages"]:
            item = dict(page)
            clock = time.monotonic()
            try:
                doc = documents[page["document_id"]]
                with pymupdf.open(checked_path(corpus, doc["path"])) as pdf:
                    selected = pdf[page["page"] - 1]
                    if selected.rect.width * selected.rect.height * (300 / 72) ** 2 > 50_000_000:
                        raise ValueError("Page raster too large")
                    pix = selected.get_pixmap(dpi=300, colorspace=pymupdf.csGRAY, alpha=False)
                    raster = output / "current-page.png"
                    pix.save(raster)
                item.update(image_sha256=sha(raster), width=pix.width, height=pix.height)
                ocr_started = time.monotonic()
                item["lines"] = recognize(raster)
                item["ocr_seconds"] = time.monotonic() - ocr_started
                item["text"] = "\n".join(line["text"] for line in item["lines"])
            except Exception as error:
                item.update(error=f"{type(error).__name__}: {error}", text="", lines=[])
            item["seconds"] = time.monotonic() - clock
            stream.write(json.dumps(item, ensure_ascii=False) + "\n")
            stream.flush()
            print(engine, page["id"], "error" if "error" in item else "ok",
                  round(item["seconds"], 2), flush=True)
    (output / "current-page.png").unlink(missing_ok=True)
    state.update(state="completed", elapsed_seconds=time.monotonic() - started,
                 predictions_sha256=sha(output / "predictions.jsonl"))
    save(output / "manifest.json", state)
    return state


def load_run(path, corpus_hash, protocol_hash, pages):
    state = read(path / "manifest.json")
    if state.get("schema") != SCHEMA or state.get("state") != "completed":
        raise ValueError("Run incomplete or unsupported")
    if state["corpus_sha256"] != corpus_hash or state["protocol_sha256"] != protocol_hash:
        raise ValueError("Cannot compare different corpus/protocol")
    if state["predictions_sha256"] != sha(path / "predictions.jsonl"):
        raise ValueError("Modified predictions")
    if state["source_sha256"] != sha(path / "source.zip"):
        raise ValueError("Modified source archive")
    rows = [json.loads(line) for line in (path / "predictions.jsonl").read_text().splitlines()]
    ids = [row["id"] for row in rows]
    if len(set(ids)) != len(ids) or set(ids) != set(pages) or state["page_ids"] != list(pages):
        raise ValueError("Prediction coverage mismatch")
    return state, rows


def aggregate(rows):
    result = {"pages": len(rows), "failed": sum(bool(r.get("error")) for r in rows),
              "seconds": sum(r["seconds"] for r in rows),
              "median_seconds": statistics.median(r["seconds"] for r in rows)}
    for metric in ("cer", "wer", "compact_cer", "digit_error_rate"):
        errors = sum(r["metrics"][metric]["errors"] for r in rows)
        units = sum(r["metrics"][metric]["reference_units"] for r in rows)
        rates = [r["metrics"][metric]["rate"] for r in rows if r["metrics"][metric]["rate"] is not None]
        result[metric] = {"errors": errors, "reference_units": units,
                          "micro": errors / units if units else None,
                          "macro": statistics.mean(rates) if rates else None}
    fields = [f for r in rows for f in r["fields"] if f["state"] == "present"]
    result["value_retention"] = {"retained": sum(f["retained"] for f in fields), "total": len(fields)}
    return result


def evaluate(corpus, runs, output):
    manifest, protocol, _ = load_corpus(corpus)
    if protocol.get("annotation_scope", "full-page") != "full-page":
        raise ValueError("CER/WER require full-page transcription annotations")
    annotations, labels = load_annotations(corpus, manifest, protocol)
    if output.exists():
        raise ValueError("Output already exists; evaluations are immutable")
    pages = {p["id"]: p for p in manifest["pages"]}
    report = {"schema": "energo-page-ocr-evaluation/1", "corpus_sha256": sha(corpus / "manifest.json"),
              "created_at": datetime.now(timezone.utc).isoformat(), "evaluator_sha256": sha(__file__),
              "protocol_sha256": sha(corpus / "protocol.json"),
              "annotations_sha256": sha(corpus / "annotations.json"),
              "reference_provenance": annotations["provenance"], "human_review": annotations["human_review"],
              "engines": {}, "limitations": protocol["limitations"]}
    raster_hashes = {}
    for path in runs:
        state, predictions = load_run(path, report["corpus_sha256"], report["protocol_sha256"], pages)
        name = state["engine"]["engine"]
        if name in report["engines"]:
            raise ValueError("Duplicate engine run")
        rows = []
        for prediction in predictions:
            pid = prediction["id"]
            for key in ("document_id", "page", "group_id", "split", "stratum"):
                if prediction[key] != pages[pid][key]:
                    raise ValueError("Prediction metadata changed")
            if prediction.get("image_sha256"):
                if pid in raster_hashes and raster_hashes[pid] != prediction["image_sha256"]:
                    raise ValueError("Different raster images; paired comparison refused")
                raster_hashes[pid] = prediction["image_sha256"]
            fields = [field | {"retained": contains_value(prediction["text"], field["surface"])
                              if field["state"] == "present" else None} for field in labels[pid]["fields"]]
            rows.append(prediction | {"metrics": page_metrics(labels[pid]["text"], prediction["text"]),
                                      "fields": fields})
        report["engines"][name] = {"manifest": state, "summary": aggregate(rows), "pages": rows,
                                   "strata": {s: aggregate([r for r in rows if r["stratum"] == s])
                                              for s in sorted({r["stratum"] for r in rows})}}
    output.mkdir(parents=True)
    with zipfile.ZipFile(output / "evaluator-source.zip", "x", zipfile.ZIP_DEFLATED) as archive:
        archive.write(__file__, "scripts/ocr_benchmark.py")
    report["evaluator_archive_sha256"] = sha(output / "evaluator-source.zip")
    save(output / "evaluation.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    runner = sub.add_parser("run")
    runner.add_argument("--engine", choices=ENGINES, required=True)
    runner.add_argument("--models", type=Path, default=ROOT / "tmp/research-independent/models")
    runner.add_argument("--vision-binary", type=Path, default=ROOT / "tmp/research-independent/vision_ocr")
    evaluator = sub.add_parser("evaluate")
    evaluator.add_argument("--runs", type=Path, nargs="+", required=True)
    for command in (runner, evaluator):
        command.add_argument("--corpus", type=Path, default=ROOT / "data/benchmarks/vsrf-pilot-v1")
        command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "run":
        run(args.corpus, args.output, args.engine, args.models, args.vision_binary)
    else:
        result = evaluate(args.corpus, args.runs, args.output)
        print(json.dumps({k: v["summary"] for k, v in result["engines"].items()}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
