import importlib.util
from pathlib import Path

MODULE = Path(__file__).parents[2] / "scripts/evaluate.py"
spec = importlib.util.spec_from_file_location("evaluate", MODULE)
evaluate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluate)


def test_empty_true_negatives_do_not_inflate_nonempty_metric():
    rows = [{"Файл": "test.pdf", "фио": "Петров Петр Петрович", "инн": "", "снилс": ""}]
    result, mismatches = evaluate.evaluate_group(rows, {"test.pdf": {"fields": {}}}, "ocr", "Файл")
    assert result["exact_correct"] == 2
    assert result["nonempty_expected"] == 1
    assert result["nonempty_accuracy"] == 0
    assert result["populated_precision"] is None
    assert len(mismatches) == 1


def test_explicit_zero_is_not_missing_or_empty():
    counts = evaluate.metric_row("rub_poshlina", "0.0", 0)
    assert counts["nonempty_correct"] == 1
    assert counts["populated_correct"] == 1
    assert counts["empty_expected"] == 0
    missing = evaluate.metric_row("rub_poshlina", "0.0", None)
    assert missing["missing_expected"] == 1


def test_unexpected_populated_values_are_counted_and_preserved():
    rows = [{"FileName": "a.xml", "rub_post": ""}]
    report, mismatches = evaluate.evaluate_group(
        rows, {"a.xml": {"fields": {"rub_post": {"value": 182.4}}}}, "xml", "FileName"
    )
    assert report["unexpected_populated"] == 1
    assert report["populated_precision"] == 0
    assert mismatches[0]["expected"] is None
    assert mismatches[0]["actual"] == 182.4


def test_normalization_preserves_identifiers_and_reports_exact_mismatch():
    assert evaluate.normalized_value("инн", "012345678901") != evaluate.normalized_value("инн", "12345678901")
    assert evaluate.normalized_value("street", "г Тест, ул. Модельная 6-я") == evaluate.normalized_value(
        "street", "г. Тест, ул 6 Модельная"
    )
    assert evaluate.exact_value("street", "Модельная 6-я") != evaluate.exact_value("street", "6 Модельная")
    assert evaluate.normalized_value("dom", "62 корп.1") != evaluate.normalized_value("dom", "62/1")


def test_extra_markers_in_positive_example_are_not_false_positives():
    report = evaluate.evaluate_triage(
        {"act.pdf": 5},
        ["order.pdf"],
        {
            "act.pdf": {"needs_lawyer": True, "markers": [{"marker_id": 5}, {"marker_id": 3}]},
            "order.pdf": {"needs_lawyer": False, "markers": []},
        },
    )
    assert report["document_precision"] == 1
    assert report["marker_recall"] == 1
    assert report["false_positive"] == 0
    assert report["additional_markers_not_exhaustively_labeled"] == [{"file": "act.pdf", "marker_ids": [3]}]


def test_missing_inference_counts_as_classification_error():
    result = evaluate.evaluate_classification({"test.xml": "fssp"}, {})
    assert result["accuracy"] == 0
    assert result["errors"][0]["actual"] == "error"


def test_failed_negative_inference_is_not_a_true_negative():
    report = evaluate.evaluate_triage({}, ["failed.pdf"], {})
    assert report["true_negative"] == 0
    assert report["negative_inference_errors"] == ["failed.pdf"]
    assert report["document_precision"] is None
    assert report["document_f1"] is None
    assert report["inference_coverage"] == 0


def test_failed_file_does_not_get_credit_for_empty_labels():
    rows = [{"Файл": "failed.pdf", "фио": "", "инн": "", "снилс": ""}]
    report, mismatches = evaluate.evaluate_group(rows, {}, "ocr", "Файл")
    assert report["exact_correct"] == report["normalized_correct"] == report["empty_correct"] == 0
    assert report["inference_missing"] == 1
    assert len(mismatches) == 3


def test_parallel_evaluation_preserves_all_inputs_and_metrics(tmp_path):
    import json
    import subprocess
    import sys

    reports = []
    for workers in (1, 2):
        report_path = tmp_path / f"report-{workers}.json"
        subprocess.run(
            [
                sys.executable,
                str(MODULE),
                "--workers",
                str(workers),
                "--output",
                str(report_path),
                "--results",
                str(tmp_path / f"results-{workers}.json"),
            ],
            check=True,
            capture_output=True,
            timeout=90,
        )
        report = json.loads(report_path.read_text())
        assert report["inference"]["workers"] == workers
        assert report["inference"]["succeeded"] == report["dataset"]["documents"] == 76
        assert report["inference"]["failed"] == report["inference"]["model_calls"] == 0
        reports.append(report)
    assert reports[0]["groups"] == reports[1]["groups"]
    assert reports[0]["classification"] == reports[1]["classification"]
    assert reports[0]["triage"] == reports[1]["triage"]


def test_full_runtime_pipeline_does_not_open_reference_tables(monkeypatch):
    import builtins
    from collections import Counter

    from app.config import ROOT, Settings
    from app.pipeline import process_file

    original_open = builtins.open
    labels = ROOT / "data/raw/courts_anonymized/labels"

    def forbid_reference_read(file, *args, **kwargs):
        if isinstance(file, (str, Path)) and Path(file).resolve().is_relative_to(labels):
            raise AssertionError("Reference answers entered the runtime pipeline")
        return original_open(file, *args, **kwargs)

    original_path_open = Path.open

    def forbid_path_read(path, *args, **kwargs):
        if path.resolve().is_relative_to(labels):
            raise AssertionError("Reference answers entered the runtime pipeline")
        return original_path_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", forbid_reference_read)
    monkeypatch.setattr(Path, "open", forbid_path_read)
    paths = sorted(
        p for p in (ROOT / "data/raw/courts_anonymized").rglob("*") if p.suffix in {".pdf", ".xml"}
    )
    paths += sorted((ROOT / "data/legal_acts").glob("*.pdf"))
    cfg = Settings(model_provider="local")
    types = Counter(process_file(path, "uploaded" + path.suffix, cfg).document_type for path in paths)
    assert types == {"court_order": 11, "execution_writ": 12, "fssp": 42, "legal_act": 11}
