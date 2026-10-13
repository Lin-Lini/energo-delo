"""Replay a small frozen local run through ProxyAPI with a conservative reservation budget."""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from app.config import Settings  # noqa: E402
from app.domain import ExtractionResult  # noqa: E402
from app.model import ModelAdapter  # noqa: E402
from app.model_client import ModelClient  # noqa: E402
from app.prompting import build_extraction_prompt  # noqa: E402
from app.validation import validate_result  # noqa: E402

from scripts.research import (  # noqa: E402
    archive_source,
    digest,
    evaluate_predictions,
    file_hash,
    load_run,
    source_snapshot,
    write_json,
)


class ReservationBudget:
    """Reserve full output and UTF-8 input bytes as a conservative token estimate.

    This is a local guard using supplied tariffs, not the provider's account budget.
    Reservations are never refunded after failures or timeouts.
    """

    def __init__(self, limit, input_price, output_price, max_output_tokens):
        if any(not math.isfinite(v) or v <= 0 for v in (limit, input_price, output_price)):
            raise ValueError("Budget and tariffs must be finite positive numbers")
        self.limit, self.input_price, self.output_price = limit, input_price, output_price
        self.max_output_tokens = max_output_tokens
        self.reserved = 0.0
        self.reservations = []
        self.halted = False

    def observe(self, usage):
        warnings = []
        if not all(
            isinstance(usage.get(k), int) and usage[k] >= 0 for k in ("prompt_tokens", "completion_tokens")
        ):
            warnings.append("usage_unavailable")
        elif usage["completion_tokens"] > self.max_output_tokens:
            # Some providers count reasoning separately from max_tokens. Do not
            # trust that assumption for any further request in this series.
            warnings.append("reported_output_exceeds_requested_limit")
        if warnings:
            self.halted = True
        return warnings

    def prompt(self, *args):
        if self.halted:
            raise ValueError("Usage assumptions failed; further requests are not sent")
        prompt = build_extraction_prompt(*args)
        self.reserve(prompt.messages, args[2])
        return prompt

    def reserve(self, messages, schema):
        """Reserve before dispatch, including for research prompts outside the app schema."""
        if self.halted:
            raise ValueError("Usage assumptions failed; further requests are not sent")
        # Include schema even for json_object, plus framing. No char/token ratio assumption.
        payload = json.dumps({"messages": messages, "schema": schema}, ensure_ascii=False)
        input_bound = len(payload.encode("utf-8")) + 4096
        reserve = (input_bound * self.input_price + self.max_output_tokens * self.output_price) / 1_000_000
        if self.reserved + reserve > self.limit:
            raise ValueError("Local cost reservation would exceed budget; request not sent")
        self.reserved += reserve
        self.reservations.append(
            {
                "input_token_estimate": input_bound,
                "output_token_limit": self.max_output_tokens,
                "reserved_rub": reserve,
            }
        )
        return self.reservations[-1]


def replay_api(
    baseline,
    output,
    config_path,
    profile,
    *,
    allow_api,
    budget_rub,
    input_price,
    output_price,
    price_date,
    max_documents=3,
    max_output_tokens=4096,
):
    if not 1 <= max_documents <= 10 or not 128 <= max_output_tokens <= 8192:
        raise ValueError("Use 1–10 documents and 128–8192 output tokens")
    date.fromisoformat(price_date)
    metadata, _, predictions = load_run(baseline)
    if len(predictions) > max_documents:
        raise ValueError("Baseline exceeds document cap; create an explicitly selected local run first")
    if metadata["settings"].get("analysis") != "local-rules":
        raise ValueError("Use an unmodified local-rules baseline")
    cfg = Settings.from_model_config(
        config_path,
        profile,
        model_retries=0,
        model_timeout=90,
        model_max_chars=12000,
        model_max_tokens=max_output_tokens,
        model_reasoning_effort="low",
        auto_mail=False,
    )
    if cfg.model_base_url != "https://api.proxyapi.ru/v1" or not ModelClient(cfg).configured:
        raise ValueError("A configured ProxyAPI unified endpoint profile is required")
    budget = ReservationBudget(budget_rub, input_price, output_price, max_output_tokens)
    settings = {
        "profile": profile,
        "analysis": "local-rules+model-missing-only",
        "model": cfg.model_name,
        "baseline_manifest_sha256": file_hash(baseline / "manifest.json"),
        "max_documents": max_documents,
        "max_context_chars": cfg.model_max_chars,
        "max_output_tokens": max_output_tokens,
        "reasoning": "low",
        "retries": 0,
        "budget_rub": budget_rub,
        "input_rub_per_million": input_price,
        "output_rub_per_million": output_price,
        "tariff_date": price_date,
    }
    if not allow_api:
        return {
            "state": "plan",
            "settings": settings,
            "documents": [p["file"] for p in predictions],
            "note": "No network request performed. Use --allow-api for the declared paid experiment.",
        }
    if output.exists():
        raise FileExistsError(output)
    # Read-only preflight does not prove inference success, but catches stale model IDs.
    if cfg.model_name not in ModelClient(cfg).list_models():
        raise ValueError("Model is absent from the live ProxyAPI catalog")
    output.mkdir(parents=True, exist_ok=False)
    metadata = metadata | {
        "state": "running",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "settings": settings,
        "config_sha256": digest(settings),
        "source": source_snapshot(),
    }
    metadata.pop("artifacts", None)
    metadata.pop("finished_at", None)
    metadata["source_archive_sha256"] = archive_source(output, metadata["source"])
    write_json(output / "manifest.json", metadata)
    results, ledger = [], []
    started = time.perf_counter()
    try:
        with (output / "predictions.jsonl").open("x", encoding="utf-8") as handle:
            for old in predictions:
                entry = {k: old[k] for k in ("file", "sha256", "group_id", "split")}
                record = {"file": old["file"], "reservation_before": budget.reserved}
                tick = time.perf_counter()
                if "result" not in old:
                    entry["error"] = old["error"]
                    record["status"] = "baseline_error"
                else:
                    result = ExtractionResult.model_validate(old["result"])
                    try:
                        result = validate_result(ModelAdapter(cfg, budget.prompt).enrich(result))
                        run = result.model_run or {}
                        record.update(
                            status=run.get("status", "skipped"),
                            error=run.get("error"),
                            usage=run.get("usage", {}),
                        )
                        if record["status"] != "skipped":
                            record["budget_warnings"] = budget.observe(record["usage"])
                        if "prompt_tokens" in record["usage"] and "completion_tokens" in record["usage"]:
                            record["estimated_cost_rub"] = (
                                record["usage"]["prompt_tokens"] * input_price
                                + record["usage"]["completion_tokens"] * output_price
                            ) / 1_000_000
                    except ValueError:
                        # Preserve the local result when the budget guard declines a request.
                        result = ExtractionResult.model_validate(old["result"])
                        record.update(
                            status="not_sent",
                            error="budget_or_prompt_validation",
                            budget_warnings=["series_halted"] if budget.halted else [],
                        )
                    entry["result"] = result.model_dump(mode="json")
                entry["elapsed_seconds"] = round(time.perf_counter() - tick, 4)
                record["reservation_after"] = budget.reserved
                record["elapsed_seconds"] = entry["elapsed_seconds"]
                ledger.append(record)
                results.append(entry)
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
                handle.flush()
                write_json(
                    output / "ledger.json",
                    {
                        "settings": settings,
                        "records": ledger,
                        "reserved_rub": budget.reserved,
                        "reservations": budget.reservations,
                    },
                )
                print(json.dumps(record, ensure_ascii=False), flush=True)
        report = evaluate_predictions(results)
        report["inference"] = {
            "documents": len(results),
            "succeeded": sum("result" in r for r in results),
            "failed": sum("error" in r for r in results),
            "seconds": round(time.perf_counter() - started, 4),
            "api_reservations": len(budget.reservations),
            "model_failures": sum(r["status"] == "failed" for r in ledger),
            "model_not_sent": sum(r["status"] == "not_sent" for r in ledger),
            "timing": "Model replay of frozen OCR; excludes OCR time.",
        }
        report["limitations"].append(
            "Fallback remains in evaluation; tariff estimates are not provider billing."
        )
        write_json(output / "evaluation.json", report)
        metadata.update(
            state="completed",
            finished_at=datetime.now(timezone.utc).isoformat(),
            artifacts={
                name: file_hash(output / name)
                for name in ("predictions.jsonl", "evaluation.json", "ledger.json")
            },
        )
        write_json(output / "manifest.json", metadata)
        return {"state": "completed", "reserved_rub": budget.reserved, "records": ledger}
    except BaseException:
        metadata["state"] = "interrupted"
        write_json(output / "manifest.json", metadata)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--budget-rub", type=float, required=True)
    parser.add_argument("--input-price", type=float, required=True, help="RUB per million input tokens")
    parser.add_argument("--output-price", type=float, required=True, help="RUB per million output tokens")
    parser.add_argument("--price-date", required=True, help="Tariff verification date YYYY-MM-DD")
    parser.add_argument("--max-documents", type=int, default=3)
    parser.add_argument("--max-output-tokens", type=int, default=4096)
    parser.add_argument("--allow-api", action="store_true")
    args = parser.parse_args()
    result = replay_api(
        args.baseline,
        args.output,
        args.config,
        args.profile,
        allow_api=args.allow_api,
        budget_rub=args.budget_rub,
        input_price=args.input_price,
        output_price=args.output_price,
        price_date=args.price_date,
        max_documents=args.max_documents,
        max_output_tokens=args.max_output_tokens,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(
        any(r["status"] in {"failed", "not_sent", "baseline_error"} for r in result.get("records", []))
    )


if __name__ == "__main__":
    raise SystemExit(main())
