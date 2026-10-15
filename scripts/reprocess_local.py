"""Preview local OCR improvements on pending documents; apply explicitly with CAS.

No model service, mail dispatch or reference tables. Reports and databases remain
local. Reviewed/edited documents are never automatically changed.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import Settings  # noqa: E402
from app.pipeline import process_file  # noqa: E402
from app.store import RevisionConflict, Store, requires_review  # noqa: E402


def meaningful(result):
    return {key: result.get(key) for key in ("document_type", "table", "fields", "issues", "needs_lawyer")}


def run(runtime, cache, output, *, apply=False, ids=None):
    if output.exists():
        raise ValueError("Выберите новый файл отчёта")
    store = Store(runtime)
    settings = Settings(runtime_dir=runtime, cache_dir=cache, model_provider="local", auto_mail=False)
    selected = ids or [r["id"] for r in store.list_documents() if r["status"] == "review"]
    report = {"profile": "local", "apply": apply, "documents": [], "applied": 0}
    for doc_id in selected:
        row = store.get(doc_id)
        entry = {"id": doc_id, "filename": row["filename"] if row else None}
        report["documents"].append(entry)
        if (
            not row
            or row["reviewed"]
            or not row["result"]
            or any(a["action"] in {"edit", "review"} for a in row["audit"])
            or any(
                f.get("status") == "corrected" or f.get("evidence", {}).get("method") == "human"
                for f in row["result"]["fields"].values()
            )
        ):
            entry["status"] = "skipped_human_or_unavailable"
            continue
        path = Path(row["path"])
        if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            entry["status"] = "source_hash_changed"
            continue
        result = process_file(path, row["filename"], settings)
        if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError("Оригинал изменился во время повторной обработки")
        new = result.model_dump(mode="json")
        entry.update(
            {
                "revision_before": row["revision"],
                "review_before": row["status"] == "review",
                "review_after": requires_review(result),
                "changed_fields": [
                    k for k, v in new["fields"].items() if v != row["result"]["fields"].get(k)
                ],
            }
        )
        if meaningful(new) == meaningful(row["result"]):
            entry["status"] = "unchanged"
        elif apply:
            try:
                store.refresh_unreviewed(doc_id, result, row["revision"], row["sha256"])
                entry["status"] = "applied"
                report["applied"] += 1
            except (ValueError, RevisionConflict) as error:
                # Preserve a partial report after a concurrent edit or unavailable row.
                entry["status"] = "conflict"
                entry["error"] = type(error).__name__
        else:
            entry["status"] = "proposed"
        print(entry["filename"], entry["status"], flush=True)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--document-ids", nargs="+")
    args = parser.parse_args()
    report = run(args.runtime, args.cache, args.output, apply=args.apply, ids=args.document_ids)
    print(json.dumps({"documents": len(report["documents"]), "applied": report["applied"]}))
    if any(e["status"] in {"conflict", "source_hash_changed"} for e in report["documents"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
