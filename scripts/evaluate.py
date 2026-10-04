"""Reproducible corpus evaluation. Reference labels enter only after inference."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import multiprocessing
import re
import sys
import time
import unicodedata
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from functools import partial
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import Settings  # noqa: E402
from app.pipeline import process_file  # noqa: E402

MONEY_FIELDS = {
    "дз_осн",
    "дз_пени",
    "дз_пошлина",
    "IdDebtSum",
    "rub_deb",
    "rub_peni",
    "rub_poshlina",
    "rub_post",
}
NUMBER_FIELDS = MONEY_FIELDS | {"соответчики_кол-во"}
IDENTIFIER_FIELDS = {"паспорт", "снилс", "инн"}
FILE_FIELDS = {"Файл", "FileName"}
ADDRESS_FIELDS = {"улица", "street", "дом", "dom", "кв", "kv"}


def empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def exact_value(field: str, value: Any) -> str:
    """CSV has no scalar types; compare money as numbers and identifiers as text."""
    if empty(value):
        return ""
    text = unicodedata.normalize("NFC", str(value)).strip()
    if field in NUMBER_FIELDS:
        try:
            number = Decimal(text)
            return format(number.normalize(), "f") if number.is_finite() else text
        except InvalidOperation:
            return text
    return text


def normalized_value(field: str, value: Any) -> str:
    text = exact_value(field, value)
    if not text:
        return ""
    if field in NUMBER_FIELDS:
        try:
            return format(Decimal(text.replace(" ", "").replace(",", ".")).normalize(), "f")
        except InvalidOperation:
            return text
    text = re.sub(r"\s+", " ", text.casefold().replace("ё", "е"))
    if field in IDENTIFIER_FIELDS:
        return re.sub(r"[\s-]", "", text)
    if field in {"дом", "dom"}:
        text = re.sub(r"корп(?:ус)?\.?\s*", "к", text)
        return re.sub(r"[\s/]", "", text)
    if field in {"улица", "street"}:
        text = re.sub(r"\bулица\b", "ул", text)
        text = re.sub(r"\bпроспект\b|пр-т", "пр-кт", text)
        text = re.sub(r"\bпереулок\b", "пер", text)
        text = re.sub(r"\b(\d+)(?:-?[яй])\b", r"\1", text)
        # Token order varies (6 Модельная / Модельная 6-я). Preserve all
        # tokens, including city and street type; no dictionary substitutions.
        return " ".join(sorted(re.findall(r"[а-яa-z0-9-]+", text)))
    if field == "соответчики_фио":
        return " | ".join(sorted(re.sub(r"\s+", " ", part).strip() for part in text.split(",")))
    return text


def ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 6) if denominator else None


def counters() -> Counter:
    return Counter(
        {
            key: 0
            for key in (
                "fields_total",
                "exact_correct",
                "normalized_correct",
                "nonempty_expected",
                "nonempty_correct",
                "populated_actual",
                "populated_correct",
                "unexpected_populated",
                "missing_expected",
                "empty_expected",
                "empty_correct",
            )
        }
    )


def metric_row(field: str, expected: Any, actual: Any) -> Counter:
    result = counters()
    is_exact = exact_value(field, expected) == exact_value(field, actual)
    is_normalized = normalized_value(field, expected) == normalized_value(field, actual)
    has_expected, has_actual = not empty(expected), not empty(actual)
    result.update(
        {
            "fields_total": 1,
            "exact_correct": int(is_exact),
            "normalized_correct": int(is_normalized),
            "nonempty_expected": int(has_expected),
            "nonempty_correct": int(has_expected and is_normalized),
            "populated_actual": int(has_actual),
            "populated_correct": int(has_actual and has_expected and is_normalized),
            "unexpected_populated": int(has_actual and not has_expected),
            "missing_expected": int(has_expected and not has_actual),
            "empty_expected": int(not has_expected),
            "empty_correct": int(not has_expected and not has_actual),
        }
    )
    return result


def summarize(counts: Counter) -> dict:
    return dict(counts) | {
        "exact_accuracy": ratio(counts["exact_correct"], counts["fields_total"]),
        "normalized_accuracy": ratio(counts["normalized_correct"], counts["fields_total"]),
        "nonempty_accuracy": ratio(counts["nonempty_correct"], counts["nonempty_expected"]),
        "populated_precision": ratio(counts["populated_correct"], counts["populated_actual"]),
    }


def evaluate_group(
    rows: list[dict], results: dict[str, dict], group: str, file_column: str
) -> tuple[dict, list[dict]]:
    aggregate = counters()
    per_field: dict[str, Counter] = {}
    per_file = []
    mismatches = []
    for row in rows:
        filename = row[file_column]
        record = results.get(filename, {})
        fields = record.get("fields", {})
        counts = counters()
        for field, expected in row.items():
            if field in FILE_FIELDS:
                continue
            actual_field = fields.get(field) or {}
            actual = actual_field.get("value")
            measurements = metric_row(field, expected, actual)
            if filename not in results:
                # Failed inference is not a correct abstention on empty reference cells.
                for key in (
                    "exact_correct",
                    "normalized_correct",
                    "nonempty_correct",
                    "populated_correct",
                    "empty_correct",
                ):
                    measurements[key] = 0
            counts.update(measurements)
            per_field.setdefault(field, counters()).update(measurements)
            if not measurements["exact_correct"]:
                mismatches.append(
                    {
                        "file": filename,
                        "field": field,
                        "expected": expected if not empty(expected) else None,
                        "actual": actual,
                        "group": group,
                        "normalized_equal": bool(measurements["normalized_correct"]),
                        "status": actual_field.get("status", "missing"),
                        "evidence": actual_field.get("evidence", {}),
                    }
                )
        aggregate.update(counts)
        per_file.append({"file": filename} | summarize(counts))
    return {
        "documents": len(rows),
        "inference_missing": sum(row[file_column] not in results for row in rows),
        **summarize(aggregate),
        "per_field": {field: summarize(counts) for field, counts in sorted(per_field.items())},
        "per_file": per_file,
    }, mismatches


def read_csv(path: Path, delimiter=",") -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle, delimiter=delimiter))


def evaluate_classification(expected: dict[str, str], records: dict[str, dict]) -> dict:
    confusion: dict[str, Counter] = {}
    failures = []
    correct = 0
    for filename, kind in expected.items():
        actual = records.get(filename, {}).get("document_type", "error")
        confusion.setdefault(kind, Counter())[actual] += 1
        correct += actual == kind
        if actual != kind:
            failures.append({"file": filename, "expected": kind, "actual": actual})
    return {
        "correct": correct,
        "total": len(expected),
        "accuracy": ratio(correct, len(expected)),
        "confusion": {key: dict(value) for key, value in confusion.items()},
        "errors": failures,
    }


def evaluate_triage(positive: dict[str, int], negatives: list[str], records: dict[str, dict]) -> dict:
    true_positive = false_negative = false_positive = true_negative = covered = 0
    details = []
    extra_markers = []
    for filename, expected_marker in positive.items():
        record = records.get(filename, {})
        ids = {marker["marker_id"] for marker in record.get("markers", [])}
        routed = bool(record.get("needs_lawyer"))
        true_positive += routed
        false_negative += not routed
        covered += expected_marker in ids
        details.append(
            {
                "file": filename,
                "expected_marker": expected_marker,
                "actual_markers": sorted(ids),
                "routed": routed,
                "covered": expected_marker in ids,
            }
        )
        if ids - {expected_marker}:
            extra_markers.append({"file": filename, "marker_ids": sorted(ids - {expected_marker})})
    negative_errors = []
    negative_inference_errors = []
    for filename in negatives:
        if filename not in records:
            negative_inference_errors.append(filename)
            continue
        routed = bool(records.get(filename, {}).get("needs_lawyer"))
        false_positive += routed
        true_negative += not routed
        if routed:
            negative_errors.append(filename)
    precision = ratio(true_positive, true_positive + false_positive)
    recall = ratio(true_positive, true_positive + false_negative)
    if negative_inference_errors:
        precision = None  # No complete precision measurement if negatives were skipped.
    return {
        "positive_documents": len(positive),
        "negative_documents": len(negatives),
        "inference_coverage": ratio(
            sum(name in records for name in positive) + len(negatives) - len(negative_inference_errors),
            len(positive) + len(negatives),
        ),
        "true_positive": true_positive,
        "false_negative": false_negative,
        "false_positive": false_positive,
        "true_negative": true_negative,
        "document_precision": precision,
        "document_recall": recall,
        "document_f1": round(2 * precision * recall / (precision + recall), 6)
        if precision and recall
        else (None if precision is None or recall is None else 0.0),
        "marker_covered": covered,
        "marker_expected": len(positive),
        "marker_recall": ratio(covered, len(positive)),
        "per_file": details,
        "negative_errors": negative_errors,
        "negative_inference_errors": negative_inference_errors,
        "additional_markers_not_exhaustively_labeled": extra_markers,
    }


def infer_document(item: tuple[str, Path], config: Settings) -> dict:
    filename, path = item
    started = time.perf_counter()
    entry = {"file": filename}
    try:
        entry["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        entry["result"] = process_file(path, filename, config).model_dump(mode="json")
    except Exception as error:
        entry["error"] = f"{type(error).__name__}: {error}"
    entry["elapsed_seconds"] = round(time.perf_counter() - started, 4)
    return entry


def infer_corpus(inputs: list[tuple[str, Path]], config: Settings, workers: int):
    if workers == 1:
        for item in inputs:
            yield infer_document(item, config)
        return
    # PDF libraries run in separate processes, just as in the application worker.
    with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        yield from pool.map(partial(infer_document, config=config), inputs, chunksize=1)


def run_evaluation(
    output: Path,
    results_output: Path,
    runtime: Path | None = None,
    cache_dir: Path | None = None,
    model_config: Path | None = None,
    model_profile: str | None = None,
    workers: int = 1,
) -> dict:
    if workers not in {1, 2, 3, 4}:
        raise ValueError("Для оценки допустимо от одного до четырёх процессов.")
    corpus = ROOT / "data/raw/courts_anonymized"
    legal = ROOT / "data/legal_acts"
    overrides = dict(
        auto_mail=False,
        runtime_dir=runtime or ROOT / "data/runtime-evaluation",
        cache_dir=cache_dir or ROOT / "data/cache",
    )
    config = (
        Settings.from_model_config(model_config, model_profile, **overrides)
        if model_config
        else Settings(model_provider="local", model_name="local-rules", **overrides)
    )
    if config.model_provider != "local":
        from app.model_client import ModelClient

        if not ModelClient(config).configured:
            raise ValueError("Модель не настроена: заполните токен и параметры профиля до оценки.")
    # Build the input list from files, not from reference rows. Every supplied
    # supported document is processed before opening the label CSVs.
    inputs = [
        (path.relative_to(corpus).as_posix(), path)
        for path in sorted(corpus.rglob("*"))
        if path.suffix.lower() in {".pdf", ".xml"}
    ]
    inputs += [("legal_acts/" + path.name, path) for path in sorted(legal.glob("*.pdf"))]
    if not inputs:
        raise FileNotFoundError("Учебный корпус отсутствует. Сначала импортируйте приложенные архивы.")
    records: dict[str, dict] = {}
    inference = []
    errors = []
    start = time.perf_counter()
    cached_before = len(list(config.cache_dir.glob("*.json"))) if config.cache_dir.exists() else 0
    for index, entry in enumerate(infer_corpus(inputs, config, workers), 1):
        filename = entry["file"]
        if "result" in entry:
            records[filename] = entry["result"]
        else:
            errors.append({"file": filename, "error": entry["error"]})
        inference.append(entry)
        print(f"[{index}/{len(inputs)}] {filename}", flush=True)
    inference_seconds = time.perf_counter() - start
    results_output.parent.mkdir(parents=True, exist_ok=True)
    results_output.write_text(json.dumps(inference, ensure_ascii=False, indent=2), encoding="utf-8")

    ocr_rows = read_csv(corpus / "labels/ocr.csv")
    xml_rows = read_csv(corpus / "labels/xml.csv")
    groups, mismatches = {}, []
    for group, rows, column in (("ocr", ocr_rows, "Файл"), ("xml", xml_rows, "FileName")):
        groups[group], differences = evaluate_group(rows, records, group, column)
        mismatches.extend(differences)
    paired_pdf_rows = [row | {"FileName": str(Path(row["FileName"]).with_suffix(".pdf"))} for row in xml_rows]
    groups["fssp_pdf_paired"], paired_differences = evaluate_group(
        paired_pdf_rows,
        records,
        "fssp_pdf_paired",
        "FileName",
    )
    groups["fssp_pdf_paired"]["reference_origin"] = "paired-XML-labels; not independently annotated PDF gold"
    mismatches.extend(paired_differences)
    expected_types = {
        row["Файл"]: "court_order" if row["тип документа"].startswith("приказ") else "execution_writ"
        for row in ocr_rows
    }
    expected_types.update({filename: "fssp" for filename, _ in inputs if filename.startswith("fssp/")})
    expected_types.update(
        {filename: "legal_act" for filename, _ in inputs if filename.startswith("legal_acts/")}
    )
    marker_rows = read_csv(legal / "Фразы и примеры.csv", delimiter=";")
    positives = {"legal_acts/" + row["Пример судебного акта"]: int(row["Номер фразы"]) for row in marker_rows}
    negatives = [
        filename
        for filename, path in inputs
        if path.suffix.lower() == ".pdf" and not filename.startswith("legal_acts/")
    ]
    pdf_records = [records.get(filename, {}) for filename, path in inputs if path.suffix.lower() == ".pdf"]
    page_methods = Counter(page["method"] for record in pdf_records for page in record.get("pages", []))
    manifest = json.loads((corpus / "manifest.json").read_text())
    legal_manifest = json.loads((legal / "manifest.json").read_text())
    report = {
        "available": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "engine": config.model_name,
        "model_profile": config.model_profile,
        "source": "open-development-corpus",
        "ratios": "0..1",
        "dataset": {
            "documents": len(inputs),
            "pdfs": len(pdf_records),
            "xmls": sum(path.suffix.lower() == ".xml" for _, path in inputs),
            "pages": manifest["pdfPages"] + legal_manifest["pageCount"],
            "processed_pdf_pages": sum(page_methods.values()),
            "page_methods": dict(page_methods),
        },
        "inference": {
            "workers": workers,
            "model_calls": sum(bool(r.get("model_run")) for r in records.values()),
            "model_failures": sum(
                (r.get("model_run") or {}).get("status") == "failed" for r in records.values()
            ),
            "model_accepted_fields": sum(
                (r.get("model_run") or {}).get("accepted", 0) for r in records.values()
            ),
            "succeeded": len(records),
            "failed": len(errors),
            "errors": errors,
            "seconds": round(inference_seconds, 4),
            "cache_files_before": cached_before,
            "timing_mode": "OCR cache enabled; warm or mixed run, not cold end-to-end OCR latency",
        },
        "groups": groups,
        "classification": evaluate_classification(expected_types, records),
        "triage": evaluate_triage(positives, negatives, records),
        "mismatches": mismatches,
        "limitations": [
            "Открытый набор использован при разработке: это проверка регрессий, а не независимая оценка обобщения.",
            "Обезличивание, перерисовка текста и JPEG-сжатие изменяют сложность OCR; метрики не переносятся на исходные реальные сканы.",
            "Парные PDF/XML не являются независимыми примерами. Числа классификации считают каждый входной файл отдельно.",
            "fssp_pdf_paired — дополнительная сверка PDF ФССП с эталоном парного XML, а не независимая разметка PDF. Эти значения не включены в ocr/xml headline-метрики.",
            "Разметка маркеров не исчерпывающая: дополнительные реальные маркеры не считаются ложными срабатываниями.",
            "44 документа основного набора используются как контроль отсутствия десяти маркеров; отрицательная разметка выведена из содержимого и назначения набора.",
            "Пустые ячейки эталона иногда содержат пропущенные значения. Все расхождения сохраняются, эталон не исправляется для повышения метрик.",
            "Качество относится только к указанному engine/profile; при сбоях модели часть результатов получена локальным fallback.",
            "Качество внешней доставки электронной почты проверяется отдельно; оценщик не отправляет письма.",
        ],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "documents": len(inputs),
                "inference_errors": len(errors),
                "ocr_nonempty": groups["ocr"]["nonempty_accuracy"],
                "xml_nonempty": groups["xml"]["nonempty_accuracy"],
                "classification": report["classification"]["accuracy"],
                "triage": report["triage"]["document_recall"],
            },
            ensure_ascii=False,
        )
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/evaluation.json")
    parser.add_argument("--results", type=Path, default=ROOT / "artifacts/results.json")
    parser.add_argument("--runtime", type=Path, default=None)
    parser.add_argument("--cache-dir", type=Path, default=None)
    parser.add_argument("--model-config", type=Path)
    parser.add_argument("--model-profile")
    parser.add_argument("--workers", type=int, choices=(1, 2, 3, 4), default=1)
    args = parser.parse_args()
    if args.model_profile and not args.model_config:
        parser.error("--model-profile требует --model-config")
    if args.model_config and (
        args.output.resolve() == (ROOT / "artifacts/evaluation.json").resolve()
        or args.results.resolve() == (ROOT / "artifacts/results.json").resolve()
    ):
        parser.error("Для сравнения модели укажите отдельные --output и --results, чтобы сохранить baseline.")
    report = run_evaluation(
        args.output,
        args.results,
        args.runtime,
        args.cache_dir,
        args.model_config,
        args.model_profile,
        args.workers,
    )
    if report["inference"]["failed"] or report["inference"]["model_failures"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
