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
