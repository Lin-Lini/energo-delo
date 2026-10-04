"""Local registry capacity measurement, deliberately excluding OCR and model latency."""

import argparse
import json
import statistics
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.store import Store  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--documents", type=int, default=10000)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/capacity-benchmark.json")
    args = parser.parse_args()
    if not 1000 <= args.documents <= 100000:
        parser.error("--documents должен быть от 1000 до 100000")
    with tempfile.TemporaryDirectory(prefix="energo-capacity-") as directory:
        store = Store(Path(directory))
        batch = store.create_batch()
        with store.connect() as db:
            db.executemany(
                "INSERT INTO documents(id,filename,path,sha256,batch_id,created_at) VALUES(?,?,?,?,?,?)",
                [
                    (
                        uuid.uuid4().hex,
                        f"Документ_{n:05}.pdf",
                        "runtime:benchmark.pdf",
                        str(n),
                        batch,
                        "2026-10-04T00:00:00Z",
                    )
                    for n in range(args.documents)
                ],
            )
        timings = []
        for _ in range(30):
            started = time.perf_counter()
            page = store.list_documents(page=200, page_size=50)
            timings.append((time.perf_counter() - started) * 1000)
        started = time.perf_counter()
        found = store.list_documents(page=1, query="документ_099")
        report = {
            "scope": "SQLite registry only; no OCR, no LLM, no network, no production SLA",
            "documents": args.documents,
            "page_size": 50,
            "returned_items": len(page["items"]),
            "iterations": len(timings),
            "median_ms": round(statistics.median(timings), 2),
            "p95_ms": round(sorted(timings)[28], 2),
            "substring_search_ms": round((time.perf_counter() - started) * 1000, 2),
            "search_matches": found["total"],
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
