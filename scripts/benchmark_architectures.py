"""Measure local worker and registry configurations in isolated temporary storage."""

import argparse
import hashlib
import json
import multiprocessing
import os
import platform
import statistics
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import Settings  # noqa: E402
from app.pipeline import process_file  # noqa: E402
from app.store import Store  # noqa: E402


def process_case(case, cache):
    path = ROOT / ("data/" + case if case.startswith("legal_acts/") else "data/raw/courts_anonymized/" + case)
    cfg = Settings(model_provider="local", cache_dir=Path(cache), auto_mail=False)
    result = process_file(path, case, cfg)
    canonical = {
        "type": result.document_type,
        "fields": {k: f.value for k, f in result.fields.items()},
        "markers": [m.marker_id for m in result.markers],
    }
    return case, hashlib.sha256(
        json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def worker_run(cases, count, cache):
    start = time.perf_counter()
    with ProcessPoolExecutor(max_workers=count, mp_context=multiprocessing.get_context("spawn")) as executor:
        futures = [executor.submit(process_case, name, str(cache)) for name in cases]
        results = dict(f.result() for f in futures)
    return round(time.perf_counter() - start, 3), results


def registry_run():
    with tempfile.TemporaryDirectory(prefix="energo-registry-options-") as temp:
        store = Store(Path(temp))
        batch = store.create_batch()
        with store.connect() as db:
            db.executemany(
                "INSERT INTO documents(id,filename,path,sha256,batch_id,created_at) VALUES(?,?,?,?,?,?)",
                [
                    (
                        f"id-{n:05}",
                        f"Документ_{n:05}.pdf",
                        "runtime:synthetic.pdf",
                        str(n),
                        batch,
                        "2026-10-04T00:00:00Z",
                    )
                    for n in range(10000)
                ],
            )
        results = {}
        for name, page in (("client_all_rows", None), ("server_page_50", 1)):
            times, sizes = [], []
            for _ in range(10):
                start = time.perf_counter()
                payload = json.dumps(
                    store.list_documents(page=page, page_size=50), ensure_ascii=False
                ).encode()
                times.append((time.perf_counter() - start) * 1000)
                sizes.append(len(payload))
            results[name] = {
                "median_ms": round(statistics.median(times), 2),
                "p95_ms": round(max(times), 2),
                "response_bytes": sizes[-1],
                "iterations": len(times),
            }
        return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cold-ocr", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Выберите новый файл отчёта; прошлое измерение не перезаписывается.")
    inputs = json.loads((ROOT / "artifacts/results-final-local.json").read_text())
    cases = [e["file"] for e in inputs]
    warm, expected = {}, None
    for count in (1, 2, 4):
        values = []
        for _ in range(3):
            elapsed, signatures = worker_run(cases, count, ROOT / "data/cache")
            expected = signatures if expected is None else expected
            assert signatures == expected, "Worker configurations changed extraction results"
            values.append(elapsed)
        warm[str(count)] = {
            "runs_seconds": values,
            "median_seconds": statistics.median(values),
            "documents": len(cases),
        }
        print(json.dumps({"workers": count, "warm": warm[str(count)]}), flush=True)
    cold = {}
    if args.cold_ocr:
        scans = ["ocr/orders_scan/ocr_001.pdf", "ocr/writs_scan/ocr_015.pdf"]
        for count in (1, 2):
            with tempfile.TemporaryDirectory(prefix="energo-cold-options-") as cache:
                elapsed, signatures = worker_run(scans, count, Path(cache))
                assert signatures == {name: expected[name] for name in scans}, "Cold OCR changed values"
                cold[str(count)] = {"seconds": elapsed, "documents": len(scans), "iterations": 1}
            print(json.dumps({"workers": count, "cold": cold[str(count)]}), flush=True)
    report = {
        "scope": "local configurations; startup included; no API/mail/network; isolated storage",
        "machine": {
            "platform": platform.system(),
            "architecture": platform.machine(),
            "logical_cpus": os.cpu_count(),
        },
        "warm_workers": warm,
        "cold_workers": cold,
        "registry_10000": registry_run(),
        "equal_extraction_signatures": True,
        "limitations": [
            "Warm worker timings use 76 documents, three repeats, cached OCR.",
            "Cold OCR uses two scans, one draw per count; not a throughput SLA.",
            "API experiments may run concurrently but have no local OCR workload.",
            "Registry rows are synthetic metadata, not 10000 real OCR documents.",
            "Single application instance; no horizontal-cluster benchmark.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
