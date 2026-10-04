"""Declared development experiments; production registry and mail are never touched."""

import argparse
import hashlib
import json
import random
import shutil
import statistics
import sys
import time
import tomllib
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.domain import ExtractedField, ExtractionResult, Issue  # noqa: E402
from app.model import ModelAdapter, normalized  # noqa: E402
from app.prompting import build_extraction_prompt  # noqa: E402
from app.validation import validate_result  # noqa: E402

from scripts.evaluate import evaluate_group, read_csv  # noqa: E402


def write_json(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    temp.replace(path)


def experimental_prompt(*args, style="qwen"):
    args = list(args)
    args[-1] = "generic" if style == "generic" else "qwen"
    prompt = build_extraction_prompt(*args)
    if style == "prose":
        blocks = json.loads(prompt.messages[0]["content"])
        lines = []
        for key, value in blocks.items():
            if isinstance(value, list):
                lines += [key + ":", *["- " + item for item in value]]
            elif isinstance(value, dict):
                lines += [key + ": " + json.dumps(value, ensure_ascii=False)]
            else:
                lines += [key + ": " + str(value)]
        prompt.messages[0]["content"] = "\n".join(lines)
    if style == "fewshot":
        examples = [
            {
                "source": "Почтовые расходы 2,50 руб.",
                "requested_fields": ["rub_post"],
                "response": {
                    "fields": {"rub_post": {"value": 2.5, "page": 1, "quote": "Почтовые расходы 2,50 руб."}}
                },
            },
            {
                "source": "Общая сумма взыскания 700 руб.",
                "requested_fields": ["rub_post"],
                "response": {"fields": {"rub_post": None}},
            },
        ]
        prompt.messages[0]["content"] += (
            "\nУчебные примеры формата; не факты текущего документа:\n"
            + json.dumps(examples, ensure_ascii=False)
        )
    prompt.metadata["prompt_version"] += "/experiment-" + style
    prompt.metadata["prompt_sha256"] = hashlib.sha256(prompt.messages[0]["content"].encode()).hexdigest()
    return prompt


def infer_task(variant, entry):
    cfg = Settings.from_model_config(
        profile=variant["profile"],
        model_reasoning_effort=variant["reasoning"],
        model_retries=0,
        auto_mail=False,
    )
    result = ExtractionResult.model_validate(entry["result"])
    if variant["architecture"] == "model_groups":
        return infer_groups(variant, entry, result, cfg)
    if variant["architecture"] == "model_fields":
        # Keep routing and filename metadata fixed; replace all other field candidates.
        result.fields = {
            key: field if key in {"Файл", "FileName", "тип документа"} else ExtractedField()
            for key, field in result.fields.items()
        }
        result.issues = []
    started = time.perf_counter()
    result = ModelAdapter(cfg, partial(experimental_prompt, style=variant["prompt"])).enrich(result)
    result = validate_result(result)
    return {
        "variant": variant["id"],
        "file": entry["file"],
        "sha256": entry["sha256"],
        "elapsed_seconds": round(time.perf_counter() - started, 4),
        "result": result.model_dump(mode="json"),
    }


def infer_groups(variant, entry, result, cfg):
    """Keep domain codes from the router; ask separate identity/case/financial groups."""
    protected = {"Файл", "FileName", "тип документа", "DocType", "DocType2", "DebtorType", "IdType"}
    identity = {
        "фамилия",
        "имя",
        "отчетство",
        "фио",
        "дата рождения",
        "паспорт",
        "снилс",
        "инн",
        "DbtrName",
        "DbtrAdr",
        "street",
        "dom",
        "kv",
    }
    case = {
        "улица",
        "дом",
        "кв",
        "дело_номер",
        "дело_дата",
        "DocDate",
        "IdDocNo",
        "IdDocDate",
        "IdDeloNo",
        "IdDeloDate",
        "IpNo",
    }
    targets = [key for key in result.fields if key not in protected]
    result.fields = {
        key: value if key in protected else ExtractedField() for key, value in result.fields.items()
    }
    result.issues = []
    runs = []
    start = time.perf_counter()
    for keys in (identity, case, set(targets) - identity - case):
        group = result.model_copy(deep=True)
        group.fields = {key: ExtractedField() for key in targets if key in keys}
        group.issues, group.model_run = [], None
        group = ModelAdapter(cfg, partial(experimental_prompt, style=variant["prompt"])).enrich(group)
        result.fields.update(group.fields)
        result.issues += group.issues
        if group.model_run:
            runs.append(group.model_run)
    result.model_run = {
        "status": "failed" if any(r["status"] == "failed" for r in runs) else "completed",
        "sub_runs": runs,
        "architecture": "model_groups",
    }
    result.engine = "experiment:model-groups:" + cfg.model_name
    return {
        "variant": variant["id"],
        "file": entry["file"],
        "sha256": entry["sha256"],
        "elapsed_seconds": round(time.perf_counter() - start, 4),
        "result": validate_result(result).model_dump(mode="json"),
    }


def consensus(local, candidate):
    """Reuse the same model-field call; disagreement abstains, never picks by gold."""
    result = ExtractionResult.model_validate(local["result"])
    other = candidate["result"]["fields"]
    for key, field in result.fields.items():
        value = other.get(key, {}).get("value")
        if field.value is None and value is not None:
            result.fields[key] = ExtractedField.model_validate(other[key])
        elif field.value is not None and value is not None and normalized(field.value) != normalized(value):
            field.value, field.status = None, "uncertain"
            result.issues.append(
                Issue(
                    code="experiment_conflict", field=key, message="Кандидаты расходятся; требуется проверка."
                )
            )
    result.model_run = candidate["result"].get("model_run")
    return local | {
        "variant": "conflict-abstention-replay",
        "reused_from": "model-fields-qwen-high",
        "result": validate_result(result).model_dump(mode="json"),
    }


def score(entries, cases):
    # Open references only after every declared generation was persisted.
    corpus = ROOT / "data/raw/courts_anonymized"
    xml = read_csv(corpus / "labels/xml.csv")
    definitions = (
        ("court", read_csv(corpus / "labels/ocr.csv"), "Файл"),
        ("xml", xml, "FileName"),
        (
            "fssp_pdf_paired",
            [row | {"FileName": str(Path(row["FileName"]).with_suffix(".pdf"))} for row in xml],
            "FileName",
        ),
    )
    records = {entry["file"]: entry["result"] for entry in entries}
    groups, mismatches = {}, []
    for name, rows, column in definitions:
        rows = [row for row in rows if row[column] in cases]
        groups[name], differences = evaluate_group(rows, records, name, column)
        mismatches += differences
    runs = []
    for entry in entries:
        run = entry["result"].get("model_run")
        if run:
            runs.extend(run.get("sub_runs", [run]))
    latencies = [r["latency_ms"] for r in runs if "latency_ms" in r]
    model_fields = [
        (e["file"], key, field)
        for e in entries
        for key, field in e["result"]["fields"].items()
        if "llm" in field["evidence"]["method"] and field["value"] is not None
    ]
    automatic = {(name, key) for name, key, field in model_fields if field["status"] == "extracted"}
    errors = [m for m in mismatches if not m["normalized_equal"]]
    return {
        "groups": groups,
        "mismatches": mismatches,
        "model_calls": len(runs),
        "model_failures": sum(r["status"] == "failed" for r in runs),
        "reported_tokens": sum(r.get("usage", {}).get("total_tokens", 0) for r in runs),
        "requests_without_usage": sum(not r.get("usage") for r in runs),
        "success_latency_median_ms": round(statistics.median(latencies)) if latencies else None,
        "model_populated_fields": len(model_fields),
        "model_automatic_fields": len(automatic),
        "model_review_fields": len(model_fields) - len(automatic),
        "automatic_mismatches": [m for m in errors if (m["file"], m["field"]) in automatic],
        "uncertain_fields": sum(
            f["status"] == "uncertain" for e in entries for f in e["result"]["fields"].values()
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config/experiments.example.toml")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--allow-api", action="store_true", help="Explicitly execute the declared paid API calls"
    )
    args = parser.parse_args()
    plan = tomllib.loads(args.config.read_text())
    assert plan["version"] == 1 and 1 <= plan["max_concurrency"] <= 2
    for variant in plan["variants"]:
        assert variant["architecture"] in {"missing_only", "model_fields", "model_groups"}
        assert variant["prompt"] in {"qwen", "generic", "prose", "fewshot"}
        assert variant["reasoning"] in {"low", "medium", "high"}
    if args.output.exists():
        parser.error("Выберите новый output: эксперимент не перезаписывает прошлые запросы.")
    baseline_path = ROOT / plan["baseline_results"]
    baseline_all = json.loads(baseline_path.read_text())
    baseline = [next(e for e in baseline_all if e["file"] == name) for name in plan["cases"]]
    args.output.mkdir(parents=True)
    # Archive trusted source only. Runtime configuration and tokens never enter it.
    snapshots = [
        *sorted((ROOT / "backend/app").rglob("*.py")),
        *sorted((ROOT / "backend/app/prompts").glob("*.json")),
        Path(__file__),
        ROOT / "scripts/evaluate.py",
        args.config,
    ]
    source_hashes = {}
    for source in snapshots:
        relative = source.resolve().relative_to(ROOT)
        target = args.output / "code_snapshot" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        source_hashes[str(relative)] = hashlib.sha256(source.read_bytes()).hexdigest()
    jobs = [(v, e) for v in plan["variants"] for e in baseline]
    random.Random(plan["seed"]).shuffle(jobs)
    frozen = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "plan": plan,
        "baseline_sha256": hashlib.sha256(baseline_path.read_bytes()).hexdigest(),
        "input_sha256": {e["file"]: e["sha256"] for e in baseline},
        "schedule": [{"variant": v["id"], "file": e["file"]} for v, e in jobs],
        "criteria": [
            "populated_precision",
            "nonempty_accuracy",
            "automatic_mismatches",
            "review_fields",
            "failures",
            "usage",
            "latency",
        ],
        "source": "declared open development subset, not an independent holdout",
        "no_training": True,
        "no_mail": True,
        "max_requests": sum(3 if v["architecture"] == "model_groups" else 1 for v, _ in jobs),
        "source_code_sha256": source_hashes,
    }
    write_json(args.output / "plan.json", frozen)
    if not args.allow_api:
        print("План сохранён; API не вызывался. Для платного прогона нужен --allow-api и новый output.")
        return
    for v in plan["variants"]:
        cfg = Settings.from_model_config(profile=v["profile"])
        assert cfg.model_provider != "local" and cfg.model_api_key
    completed = {v["id"]: [] for v in plan["variants"]}
    with ProcessPoolExecutor(max_workers=plan["max_concurrency"]) as executor:
        pending = {executor.submit(infer_task, v, e): (v, e) for v, e in jobs}
        for future in as_completed(pending):
            v, entry = pending[future]
            result = future.result()
            completed[v["id"]].append(result)
            write_json(args.output / (v["id"] + ".json"), completed[v["id"]])
            print(
                json.dumps(
                    {
                        "variant": v["id"],
                        "file": entry["file"],
                        "status": (result["result"].get("model_run") or {}).get("status", "no-call"),
                    }
                ),
                flush=True,
            )
    completed["rules-only"] = baseline
    if "model-fields-qwen-high" in completed:
        direct = {e["file"]: e for e in completed["model-fields-qwen-high"]}
        completed["conflict-abstention-replay"] = [consensus(e, direct[e["file"]]) for e in baseline]
    for name in ("rules-only", "conflict-abstention-replay"):
        if name in completed:
            write_json(args.output / (name + ".json"), completed[name])
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "plan_sha256": hashlib.sha256((args.output / "plan.json").read_bytes()).hexdigest(),
        "variants": {name: score(entries, plan["cases"]) for name, entries in completed.items()},
        "limitations": [
            f"{len(plan['cases'])} open development documents, one draw per configuration; no significance or generalization claim.",
            "Same saved local OCR and routing reused; not a cold end-to-end benchmark.",
            "Two concurrent requests and shuffled schedule reduce fixed order bias, not provider load variance.",
            "FSSP PDF reference is paired XML, not independent PDF gold.",
            "Consensus is an offline replay of the same direct call, not extra independent model evidence.",
            "Automatic mismatches are against imperfect open references; absence in this sample does not calibrate production risk.",
        ],
    }
    write_json(args.output / "report.json", report)
    print(
        json.dumps(
            {
                name: {
                    key: data[key]
                    for key in (
                        "model_calls",
                        "model_failures",
                        "reported_tokens",
                        "model_automatic_fields",
                        "model_review_fields",
                    )
                }
                for name, data in report["variants"].items()
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
