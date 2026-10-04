"""Small paid API smoke run on three declared regression cases, not a holdout."""

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import Settings  # noqa: E402
from app.pipeline import process_file  # noqa: E402

CASES = (
    "ocr/writs_scan/ocr_015.pdf",
    "fssp/O_IP_ACT_REOPEN_CANCEL/fssp_013.xml",
    "fssp/O_IP_ACT_RETURN/fssp_018.pdf",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config/models.local.toml")
    parser.add_argument("--profile", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    config = Settings.from_model_config(args.config, args.profile, auto_mail=False)
    entries = []
    for filename in CASES:
        started = time.perf_counter()
        result = process_file(ROOT / "data/raw/courts_anonymized" / filename, filename, config)
        entry = {
            "file": filename,
            "elapsed_seconds": round(time.perf_counter() - started, 3),
            "result": result.model_dump(mode="json"),
        }
        entries.append(entry)
        print(json.dumps({"file": filename, "model_run": result.model_run}, ensure_ascii=False), flush=True)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "profile": args.profile,
        "source": "three declared open-development regression cases, not an independent test",
        "results": entries,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    if any((entry["result"].get("model_run") or {}).get("status") == "failed" for entry in entries):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
