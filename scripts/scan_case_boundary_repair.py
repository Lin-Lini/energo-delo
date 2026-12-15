"""Post-hoc repair of lost line boundaries in the exposed v2 case parser.

Does not restore a fallback to narrative case numbers. Inference is saved before
gold is opened. This is a separate exploratory result, not the frozen v2 score.
"""

import argparse
import json
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import scan_layout_research as v2  # noqa: E402


def candidates(text):
    prepared = "\n".join(v2.normalize(line.replace("№", "№ ")) for line in text.splitlines())
    return [
        {"value": v2.re.sub(r"\s+", "", m[0]).lower().replace("a", "а"), "quote": m[0]}
        for m in v2.CASE.finditer(prepared)
    ]


def analyze(pages):
    result = v2.analyze(pages)
    if not pages:
        return result
    first = pages[0]
    text = first.get("logical_regions", [{}])[0].get("text", first["text"])
    stop = v2.NARRATIVE.search(text)
    cs = candidates(text[: min(stop.start() if stop else len(text), 2500)])
    item = v2.v1.field()
    if len({c["value"] for c in cs}) == 1:
        c = cs[0]
        quote = v2.normalize(c["quote"])
        if quote in v2.normalize(first["text"]):
            item = v2.v1.field(c["value"], first["page"], c["quote"])
    result["fields"]["case_number"] = item
    result["boundary_repair_audit"] = cs
    return result


def run(corpus, runs, output, plan):
    policy = v2.read(plan)
    if policy["script_sha256"] != v2.sha(__file__) or policy["v2_sha256"] != v2.sha(v2.__file__):
        raise ValueError("Frozen repair code changed")
    if output.exists():
        raise ValueError("Output exists")
    output.mkdir(parents=True)
    v2.archive(output)
    with zipfile.ZipFile(output / "source.zip", "a", zipfile.ZIP_DEFLATED) as z:
        z.write(__file__, "scripts/scan_case_boundary_repair.py")
    predictions, inputs = [], {}
    for path in runs:
        _, _, state, rows = v2.v1.checked_run(corpus, path)
        engine = state["engine"]["engine"]
        if engine in inputs:
            raise ValueError("Duplicate engine")
        inputs[engine] = {
            "path": str(path),
            "manifest_sha256": v2.sha(path / "manifest.json"),
            "predictions_sha256": v2.sha(path / "predictions.jsonl"),
        }
        groups = defaultdict(list)
        for row in rows:
            groups[row["document_id"]].append(row)
        for did, pages in groups.items():
            pages.sort(key=lambda p: p["page"])
            result = analyze(pages)
            for name, item in result["fields"].items():
                item["supported"] = v2.supported(name, item, pages)
            predictions.append(
                {
                    "document_id": did,
                    "engine": engine,
                    "ocr_failed": any(p.get("error") for p in pages),
                    **result,
                }
            )
    v2.save(output / "predictions.json", predictions)
    _, protocol, _ = v2.load_corpus(corpus)
    if v2.sha(corpus / "annotations.json") != protocol["annotations_sha256"]:
        raise ValueError("Gold changed")
    gold = {d["document_id"]: d for d in v2.read(corpus / "annotations.json")["documents"]}
    summary, fields = defaultdict(Counter), []
    for p in predictions:
        for name, item in p["fields"].items():
            target = gold[p["document_id"]]["fields"][name]
            if target["state"] in {"unreadable", "ambiguous"} and not p["ocr_failed"]:
                score = "correct_abstention" if item["state"] == "uncertain" else "wrong"
            else:
                score = v2.v1.score(target, item, p["ocr_failed"])
            summary[p["engine"]][score] += 1
            fields.append(
                {
                    "document_id": p["document_id"],
                    "engine": p["engine"],
                    "field": name,
                    "outcome": score,
                    "gold": target,
                    "prediction": item,
                }
            )
    v2.save(output / "evaluation.json", {"summary": summary, "fields": fields})
    v2.save(
        output / "manifest.json",
        {
            "schema": "energo-case-boundary-repair/1",
            "state": "completed",
            "created_at": v2.v1.now(),
            "interpretation": "Exploratory post-hoc; preserve frozen v2 results",
            "plan_sha256": v2.sha(plan),
            "source_sha256": v2.sha(output / "source.zip"),
            "corpus_sha256": v2.sha(corpus / "manifest.json"),
            "protocol_sha256": v2.sha(corpus / "protocol.json"),
            "annotations_sha256": v2.sha(corpus / "annotations.json"),
            "predictions_sha256": v2.sha(output / "predictions.json"),
            "evaluation_sha256": v2.sha(output / "evaluation.json"),
            "inputs": inputs,
        },
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("corpus", "output", "plan"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--runs", type=Path, nargs="+", required=True)
    run(**vars(parser.parse_args()))
