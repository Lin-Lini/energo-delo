"""Exploratory replay of frozen automatic OSD decisions through another OCR engine."""

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402
from PIL import Image  # noqa: E402

from scripts.hard_scan_analysis import archive, checked_run, now  # noqa: E402
from scripts.ocr_benchmark import checked_path, prepare_engine, read, save, sha  # noqa: E402


def run(corpus, baseline, decisions, output, plan):
    manifest, protocol, state, rows = checked_run(corpus, baseline)
    _, _, orientation_state, orientation_rows = checked_run(corpus, decisions)
    policy = read(plan)
    if output.exists() or orientation_state["engine"]["engine"] != "tesseract-osd":
        raise ValueError("Use immutable OSD decisions and a new output")
    if policy["baseline_manifest_sha256"] != sha(baseline / "manifest.json") or policy[
        "decisions_manifest_sha256"
    ] != sha(decisions / "manifest.json"):
        raise ValueError("Exploratory plan input changed")
    if policy["script_sha256"] != sha(__file__):
        raise ValueError("Replay source changed after freeze")
    output.mkdir(parents=True)
    recognize, engine_info = prepare_engine(
        state["engine"]["engine"],
        ROOT / "tmp/research-independent/models",
        ROOT / "tmp/research-independent/vision_ocr",
    )
    metadata = dict(state)
    metadata.update(
        state="running",
        started_at=now(),
        source_sha256=archive(output),
        engine={
            "engine": state["engine"]["engine"] + "-osd",
            "base": engine_info,
            "orientation": protocol["orientation_ablation"],
        },
        exploratory_plan=policy,
        exploratory_plan_sha256=sha(plan),
        baseline_manifest_sha256=sha(baseline / "manifest.json"),
        decisions_manifest_sha256=sha(decisions / "manifest.json"),
    )
    save(output / "manifest.json", metadata)
    docs = {d["id"]: d for d in manifest["documents"]}
    started = time.monotonic()
    with (output / "predictions.jsonl").open("x") as handle:
        for old, decision in zip(rows, orientation_rows, strict=True):
            parent = decision.get("parent_image_sha256", decision["image_sha256"])
            if old["id"] != decision["id"] or old["image_sha256"] != parent:
                raise ValueError("Different physical source rasters")
            row = dict(old)
            angle = decision["orientation"]["rotate"]
            row["orientation"] = dict(decision["orientation"])
            row["orientation"].update(reused_decision=True, replay_seconds=0.0)
            if angle:
                osd = decision["orientation"]["osd"]
                if (
                    angle not in (90, 180, 270)
                    or angle != int(osd["rotate"])
                    or osd["orientation_conf"]
                    < protocol["orientation_ablation"]["minimum_orientation_confidence"]
                ):
                    raise ValueError("Unapproved orientation")
                tick = time.monotonic()
                try:
                    with pymupdf.open(checked_path(corpus, docs[row["document_id"]]["path"])) as doc:
                        pix = doc[row["page"] - 1].get_pixmap(dpi=300, colorspace=pymupdf.csGRAY, alpha=False)
                        path = output / "current-page.png"
                        pix.save(path)
                    if sha(path) != parent:
                        raise ValueError("Changed raster")
                    with Image.open(path) as im:
                        im.rotate(-angle, expand=True).save(path)
                    if sha(path) != decision["image_sha256"]:
                        raise ValueError("Rotation differs from OSD comparator")
                    row.update(parent_image_sha256=parent, image_sha256=sha(path))
                    with Image.open(path) as im:
                        row["width"], row["height"] = im.size
                    row["lines"] = recognize(path)
                    row["text"] = "\n".join(line["text"] for line in row["lines"])
                    row.pop("error", None)
                except Exception as error:
                    row.update(error=type(error).__name__, text="", lines=[])
                row["orientation"]["replay_seconds"] = time.monotonic() - tick
            row["seconds"] = (
                old["seconds"] + row["orientation"]["seconds"] + row["orientation"]["replay_seconds"]
            )
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
            print(row["id"], angle, "error" if row.get("error") else "ok", flush=True)
    (output / "current-page.png").unlink(missing_ok=True)
    metadata.update(
        state="completed",
        elapsed_seconds=time.monotonic() - started,
        predictions_sha256=sha(output / "predictions.jsonl"),
    )
    save(output / "manifest.json", metadata)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("corpus", "baseline", "decisions", "output", "plan"):
        p.add_argument("--" + key, type=Path, required=True)
    run(**vars(p.parse_args()))
