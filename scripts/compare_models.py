"""Compare saved API runs without generating documents or sending mail."""

import hashlib
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.revalidate_model_results import metrics, revalidate  # noqa: E402

KEYS = (
    "nonempty_correct",
    "nonempty_expected",
    "nonempty_accuracy",
    "exact_accuracy",
    "populated_precision",
    "unexpected_populated",
    "missing_expected",
)


def main():
    profiles = {}
    for slug in ("local-model-integration", "gpt-oss", "qwen"):
        results_path = ROOT / f"artifacts/results-{slug}.json"
        report_path = ROOT / f"artifacts/evaluation-{slug}.json"
        if not report_path.exists() or not results_path.exists():
            raise SystemExit(f"Прогон ещё не завершён: {slug}")
        report = json.loads(report_path.read_text())
        entries = json.loads(results_path.read_text())
        runs = [e["result"]["model_run"] for e in entries if e.get("result", {}).get("model_run")]
        success = [r for r in runs if r["status"] == "completed"]
        latencies = sorted(r["latency_ms"] for r in success if "latency_ms" in r)
        replay, rejected = revalidate(entries)
        profiles[slug] = {
            "engine": report["engine"],
            "profile": report.get("model_profile"),
            "input_results_sha256": hashlib.sha256(results_path.read_bytes()).hexdigest(),
            "documents": len(entries),
            "model_calls": len(runs),
            "model_failures": sum(r["status"] == "failed" for r in runs),
            "failure_codes": dict(
                Counter(r.get("error", "unknown") for r in runs if r["status"] == "failed")
            ),
            "accepted_before_hardening": sum(r.get("accepted", 0) for r in runs),
            "guard_replay_rejected": len(rejected),
            "api_success_latency_p50_ms": round(statistics.median(latencies)) if latencies else None,
            "api_success_latency_p95_ms": latencies[max(0, (len(latencies) * 95 + 99) // 100 - 1)]
            if latencies
            else None,
            "reported_tokens_successful_requests": {
                key: sum(r.get("usage", {}).get(key, 0) for r in success)
                for key in ("prompt_tokens", "completion_tokens", "total_tokens")
            },
            "reported_tokens_available_all_requests": {
                key: sum(r.get("usage", {}).get(key, 0) for r in runs)
                for key in ("prompt_tokens", "completion_tokens", "total_tokens")
            },
            "requests_without_reported_usage": sum(not r.get("usage") for r in runs),
            "pipeline_seconds": report["inference"]["seconds"],
            "raw_groups": {k: {name: v[name] for name in KEYS} for k, v in metrics(entries).items()},
            "guard_replay_groups": {k: {name: v[name] for name in KEYS} for k, v in metrics(replay).items()},
        }
    comparison = {
        "mode": "Two full real API runs with the original prompt, plus a separate offline guard replay",
        "recommended_working_profile": "proxy-qwen",
        "reason": "Explicitly allowed model; user preference and measured reliability/performance. No claimed accuracy improvement.",
        "profiles": profiles,
        "limitations": [
            "Open development corpus; no training, but rules and guards tuned after inspecting its examples.",
            "Full API runs predate contract 1.2; current prompt was tested separately on three declared Qwen regressions.",
            "Offline replay is not new inference and cannot recover candidates that were null/rejected originally.",
            "Missing-only enrichment cannot fix existing rule errors; source occurrence does not prove entity role.",
            "API runs ran concurrently, with warm/mixed OCR cache. Success-only latency excludes failed requests.",
            "Token counters exclude calls whose usage was unavailable; no ruble cost or billing assertion.",
            "FSSP PDF diagnostics use paired XML labels, not independent PDF annotations.",
        ],
    }
    output = ROOT / "artifacts/model-comparison.json"
    output.write_text(json.dumps(comparison, ensure_ascii=False, indent=2))
    print(
        json.dumps(
            {
                k: {
                    name: p[name]
                    for name in (
                        "model_calls",
                        "model_failures",
                        "api_success_latency_p50_ms",
                        "pipeline_seconds",
                    )
                }
                for k, p in profiles.items()
            }
        )
    )


if __name__ == "__main__":
    main()
