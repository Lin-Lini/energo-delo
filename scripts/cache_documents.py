"""Prepare OCR caches without consulting annotations. Run from the repo root."""

import concurrent.futures
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.pdf_reader import read_pdf  # noqa: E402


def process(path: Path):
    pages = read_pdf(path, ROOT / "data/cache")
    output = ROOT / "artifacts/text" / f"{path.stem}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps([p.model_dump() for p in pages], ensure_ascii=False, indent=2))
    return path.name, len(pages), sum(p.method == "ocr" for p in pages)


if __name__ == "__main__":
    files = sorted((ROOT / "data/raw").rglob("*.pdf")) + sorted((ROOT / "data/legal_acts").glob("*.pdf"))
    with concurrent.futures.ProcessPoolExecutor(max_workers=4) as pool:
        for name, pages, ocr in pool.map(process, files):
            print(f"{name}: {pages} pages, {ocr} OCR", flush=True)
