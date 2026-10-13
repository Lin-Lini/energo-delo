import importlib.util
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
spec = importlib.util.spec_from_file_location("case_ocr", Path(__file__).parents[2] / "scripts/case_ocr.py")
case = importlib.util.module_from_spec(spec)
spec.loader.exec_module(case)


def line(text, y=100):
    return {"text": text, "bbox_pixels": [0, y, 900, y + 20]}


@pytest.mark.parametrize("raw", ["А40-001/2024", "АКПИ18-67", "АПЛ24-224"])
def test_valid_identifiers_keep_digits_and_raw_evidence(raw):
    found = case.candidates([line("Дело №" + raw)], True)
    assert found[0]["raw"] == found[0]["value"] == raw
    assert found[0]["changes"] == []


def test_homoglyph_is_explicit_and_scoped_to_leading_a():
    raw = "A40 – 001 / 2024"
    text = "Имя A, номер " + raw
    found = case.candidates([line(text)], True)[0]
    assert found["value"] == "А40-001/2024"
    assert found["raw"] == raw and found["line"] == text
    assert len(found["changes"]) == 2
    assert case.candidates([line(raw)], False)[0]["value"] == "A40-001/2024"


@pytest.mark.parametrize("raw", ["AKTIM25-215", "АКПИ!8-67", "А40-00I/2024", "А40-12/20245",
                                     "ХА40-12/2024", "А40-12/2024/1", "A40-1O/2024", "А40-12/2024-2",
                                     "А40-１２/2024", "А40-1 2/2024"])
def test_malformed_identifiers_never_get_digit_repairs_or_substring_matches(raw):
    assert case.candidates([line(raw)], True) == []


def test_administrative_heading_has_scope_but_conflicts_are_not_voted_away():
    rows = [line("Дело АПЛ24-224"), line("по делу АКПИ24-50", 700)]
    assert case.resolve(rows, 1, 1000, True)["value"] == "АПЛ24-224"
    assert case.resolve(rows, 2, 1000, True)["status"] == "conflict"
    ambiguous = case.resolve([line("А40-1/2024 А40-2/2024")], 1, 1000, True)
    alternate = case.resolve([line("А40-1/2024")], 1, 1000, True)
    assert case.reconcile(ambiguous, alternate)["value"] is None
    missing = case.resolve([line("АКПИ!8-67")], 1, 1000, True)
    assert case.reconcile(missing, alternate)["value"] == "А40-1/2024"


def test_conflicting_digits_survive_canonicalization():
    decision = case.resolve([line("A40-001/2024 А40-002/2024")], 1, 1000, True)
    assert decision["status"] == "conflict"
    assert decision["considered_values"] == ["А40-001/2024", "А40-002/2024"]


def test_selective_cost_excludes_unconditional_comparator_work():
    row = {"trigger": False, "observations": {
        key: {"seconds": seconds, "area_fraction": area}
        for key, seconds, area in [("tesseract-page", 2, 1), ("tesseract-heading", 1, .35),
                                   ("apple-page", 3, 1), ("apple-crop", .5, .35)]}}
    assert case.policy_cost(row, "selective-apple-crop")["apple_calls"] == 0
    row["trigger"] = True
    assert case.policy_cost(row, "selective-apple-crop")["seconds"] == 3.5
    assert case.policy_cost(row, "selective-apple-page")["seconds"] == 6
    assert case.policy_cost(row, "apple-page-canonical")["calls"] == 1


def test_observation_errors_are_retained():
    from PIL import Image

    def fail(image):
        raise TimeoutError("fixture timeout")

    row = case.observe(fail, "fixture", Image.new("L", (10, 10)), 20)
    assert row["lines"] == []
    assert row["area_fraction"] == .5
    assert "TimeoutError" in row["error"]


@pytest.mark.parametrize("field_state", ["present", "absent"])
def test_run_does_not_read_gold_and_evaluation_preserves_failures(tmp_path, monkeypatch, field_state):
    from test_ocr_benchmark import corpus_fixture

    corpus = corpus_fixture(tmp_path / "corpus")
    label_path = corpus / "annotations.json"
    labels = case.bench.read(label_path)
    labels["pages"][0]["fields"][0].update(field="case_number", value="А40-123/2024",
                                         surface="А40-123/2024", quote="А40-123/2024")
    if field_state == "absent":
        labels["pages"][0]["fields"][0].update(state="absent", value=None, surface=None, quote=None)
    (corpus / "reference.txt").write_text("А40-123/2024")
    labels["pages"][0]["reference_sha256"] = case.bench.sha(corpus / "reference.txt")
    case.bench.save(label_path, labels)
    protocol = case.bench.read(corpus / "protocol.json")
    protocol["annotations_sha256"] = case.bench.sha(label_path)
    protocol["annotation_scope"] = "case-field-only"
    case.bench.save(corpus / "protocol.json", protocol)
    reader = case.bench.read

    def safe_read(path):
        assert Path(path).name not in {"annotations.json", "reference.txt"}
        return reader(path)

    def fail(image):
        raise TimeoutError("fixture")

    monkeypatch.setattr(case.bench, "read", safe_read)
    monkeypatch.setattr(case.bench, "prepare_engine", lambda *args: (fail, {"engine": args[0]}))
    monkeypatch.setattr(case.bench, "tesseract_lines", fail)
    case.run(corpus, tmp_path / "run", None)
    monkeypatch.setattr(case.bench, "read", reader)
    report = case.evaluate(corpus, tmp_path / "run", tmp_path / "evaluation")
    assert report["summary"]["selective-apple-crop"]["failed"] == 1
    assert report["summary"]["selective-apple-crop"]["correct-absence"] == 0
    assert report["summary"]["selective-apple-crop"]["failed_calls"] == 2
    with pytest.raises(ValueError, match="full-page"):
        case.bench.evaluate(corpus, [], tmp_path / "invalid-cer")
    with pytest.raises(ValueError, match="exists"):
        case.run(corpus, tmp_path / "run", None)
    (tmp_path / "run/predictions.jsonl").write_text("{}\n")
    with pytest.raises(ValueError, match="Hash mismatch"):
        case.evaluate(corpus, tmp_path / "run", tmp_path / "tampered")
