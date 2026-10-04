"""Replay current acceptance guards over saved model additions, without API calls.

This is a validation replay, not a new model generation. Raw results remain unchanged.
Only previously accepted values can be inspected; rejected/null candidates cannot be recovered.
"""

import argparse
import copy
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from app.model import IDENTIFIER_FIELDS, normalized, semantic_support, supported  # noqa: E402
from app.validation import validate_value  # noqa: E402

from scripts.evaluate import evaluate_group, read_csv  # noqa: E402


def revalidate(entries: list[dict]) -> tuple[list[dict], list[dict]]:
    replay = copy.deepcopy(entries)
    rejected = []
    for entry in replay:
        result = entry.get("result", {})
        for key, field in result.get("fields", {}).items():
            evidence = field.get("evidence") or {}
            value = field.get("value")
            if "llm" not in evidence.get("method", "") or value is None:
                continue
            quote = evidence.get("quote", "")
            page = next((p for p in result["pages"] if p["number"] == evidence.get("page")), None)
            reason = None
            if (
                page is None
                or normalized(quote) not in normalized(page["text"])
                or not supported(value, quote)
            ):
                reason = "source_support"
            elif key in IDENTIFIER_FIELDS and (
                not isinstance(value, str)
                or not re.search(
                    r"(?<![\w/-])" + re.escape(normalized(value)) + r"(?![\w/-])",
                    normalized(quote),
                )
            ):
                reason = "identifier_boundary"
            else:
                try:
                    validate_value(key, value)
                except ValueError:
                    reason = "invalid_format"
                if reason is None and not semantic_support(key, value, quote):
                    reason = "field_meaning"
            if reason:
                rejected.append(
                    {"file": entry["file"], "field": key, "value": value, "quote": quote, "reason": reason}
                )
                field["value"], field["status"], field["confidence"] = None, "missing", 0.0
                result["issues"].append(
                    {
                        "code": "validation_replay_rejected",
                        "field": key,
                        "severity": "warning",
                        "message": "Сохранённое дополнение отклонено новыми проверками; это replay, не новый API-ответ.",
                    }
                )
    return replay, rejected


def metrics(entries):
    records = {entry["file"]: entry["result"] for entry in entries if "result" in entry}
    corpus = ROOT / "data/raw/courts_anonymized"
    xml = read_csv(corpus / "labels/xml.csv")
    paired = [row | {"FileName": str(Path(row["FileName"]).with_suffix(".pdf"))} for row in xml]
    return {
        group: evaluate_group(rows, records, group, column)[0]
        for group, rows, column in (
            ("ocr", read_csv(corpus / "labels/ocr.csv"), "Файл"),
            ("xml", xml, "FileName"),
            ("fssp_pdf_paired", paired, "FileName"),
        )
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    entries = json.loads(args.results.read_text())
    replay, rejected = revalidate(entries)
    report = {
        "mode": "offline acceptance-guard replay; not a new generation",
        "source_results": args.results.name,
        "guard_version": "1.2",
        "inspected_nonnull_additions": sum(
            "llm" in f.get("evidence", {}).get("method", "") and f.get("value") is not None
            for e in entries
            for f in e.get("result", {}).get("fields", {}).values()
        ),
        "rejected_additions": rejected,
        "raw_groups": metrics(entries),
        "revalidated_groups": metrics(replay),
        "limitations": [
            "Source results were generated with the earlier prompt, before field descriptions and new guards.",
            "Only saved accepted candidates are replayed; raw full model responses were not retained.",
            "PDF FSSP uses paired XML labels, not independently annotated PDF gold.",
            "Open development corpus; guard changes motivated by observed failures. No holdout claim.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(
        json.dumps(
            {
                "inspected": report["inspected_nonnull_additions"],
                "rejected": len(rejected),
                "nonempty": {k: g["nonempty_accuracy"] for k, g in report["revalidated_groups"].items()},
            }
        )
    )


if __name__ == "__main__":
    main()
