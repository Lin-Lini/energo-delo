"""Exploratory EasyOCR canvas-size control on previously gated spread pages."""

import argparse
import copy
import importlib.metadata
import json
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402
from PIL import Image  # noqa: E402

from scripts.scan_layout_research import archive, checked_path, read, save, sha, v1  # noqa: E402


def run(corpus, baseline, decisions, output, plan):
    policy = read(plan)
    if (
        policy["script_sha256"] != sha(__file__)
        or policy["baseline_sha256"] != sha(baseline / "manifest.json")
        or policy["decisions_sha256"] != sha(decisions / "manifest.json")
    ):
        raise ValueError("Scale policy inputs changed")
    manifest, _, state, rows = v1.checked_run(corpus, baseline)
    _, _, _, cuts = v1.checked_run(corpus, decisions)
    if state["engine"]["engine"] != "easyocr-osd" or output.exists():
        raise ValueError("Requires frozen EasyOCR-OSD and fresh output")
    import easyocr
    import torch

    if importlib.metadata.version("easyocr") != "1.7.2":
        raise ValueError("Requires EasyOCR1.7.2")
    weights = ROOT / "tmp/research-independent/models"
    for name, digest in state["engine"]["base"]["weights"].items():
        if sha(weights / name) != digest:
            raise ValueError("Model weights changed")
    torch.set_num_threads(4)
    reader = easyocr.Reader(
        ["ru", "en"], gpu=False, model_storage_directory=str(weights), download_enabled=False, verbose=False
    )
    output.mkdir(parents=True)
    archive(output)
    with zipfile.ZipFile(output / "source.zip", "a", zipfile.ZIP_DEFLATED) as z:
        z.write(__file__, "scripts/scan_scale_ablation.py")
    metadata = copy.deepcopy(state)
    metadata.update(
        state="running",
        started_at=v1.now(),
        source_sha256=sha(output / "source.zip"),
        policy=policy,
        policy_sha256=sha(plan),
    )
    metadata["engine"] = {
        "engine": "easyocr-osd-native-scale",
        "base": state["engine"],
        "canvas_size": 4096,
        "other_parameters": "unchanged",
    }
    save(output / "manifest.json", metadata)
    docs = {d["id"]: d for d in manifest["documents"]}
    with (output / "predictions.jsonl").open("x") as f:
        for old, decision in zip(rows, cuts, strict=True):
            if old["id"] != decision["id"] or old["image_sha256"] != decision["image_sha256"]:
                raise ValueError("Decision image mismatch")
            row = copy.deepcopy(old)
            row["scale_ablation"] = {"applied": decision["layout"]["accepted"], "seconds": 0.0}
            if decision["layout"]["accepted"]:
                tick = time.monotonic()
                path = output / "current.png"
                with pymupdf.open(checked_path(corpus, docs[row["document_id"]]["path"])) as pdf:
                    pdf[row["page"] - 1].get_pixmap(dpi=300, colorspace=pymupdf.csGRAY, alpha=False).save(
                        path
                    )
                if sha(path) != row.get("parent_image_sha256", row["image_sha256"]):
                    raise ValueError("Original raster changed")
                angle = row.get("orientation", {}).get("rotate", 0)
                if angle:
                    with Image.open(path) as im:
                        im.rotate(-angle, expand=True).save(path)
                if sha(path) != row["image_sha256"]:
                    raise ValueError("Oriented raster changed")
                try:
                    recognized = reader.readtext(
                        str(path),
                        decoder="greedy",
                        canvas_size=4096,
                        mag_ratio=1,
                        paragraph=False,
                        batch_size=1,
                        workers=0,
                    )
                    row["lines"] = [
                        {
                            "text": text,
                            "confidence": float(conf),
                            "bbox_pixels": [
                                float(min(p[0] for p in box)),
                                float(min(p[1] for p in box)),
                                float(max(p[0] for p in box)),
                                float(max(p[1] for p in box)),
                            ],
                        }
                        for box, text, conf in recognized
                    ]
                    row["text"] = "\n".join(line["text"] for line in row["lines"])
                    row.pop("error", None)
                except Exception as error:
                    row.update(error=type(error).__name__, text="", lines=[])
                row["scale_ablation"]["seconds"] = time.monotonic() - tick
                path.unlink(missing_ok=True)
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            print(row["id"], row["scale_ablation"], flush=True)
    metadata.update(state="completed", predictions_sha256=sha(output / "predictions.jsonl"))
    save(output / "manifest.json", metadata)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("corpus", "baseline", "decisions", "output", "plan"):
        parser.add_argument("--" + key, type=Path, required=True)
    run(**vars(parser.parse_args()))
