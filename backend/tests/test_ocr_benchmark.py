import importlib.util
import itertools
import json
from pathlib import Path

import pymupdf
import pytest

spec = importlib.util.spec_from_file_location(
    "ocr_benchmark", Path(__file__).parents[2] / "scripts/ocr_benchmark.py"
)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def test_exact_edit_distance_matches_dynamic_programming_for_short_sequences():
    def reference(a, b):
        row = list(range(len(b) + 1))
        for i, x in enumerate(a, 1):
            current = [i]
            for j, y in enumerate(b, 1):
                current.append(min(row[j] + 1, current[-1] + 1, row[j - 1] + (x != y)))
            row = current
        return row[-1]

    sequences = ["".join(p) for n in range(5) for p in itertools.product("ab", repeat=n)]
    for a, b in itertools.product(sequences, repeat=2):
        assert bench.distance(a, b) == reference(a, b)
        assert bench.distance(list(a), list(b)) == reference(a, b)


def test_metrics_include_failed_pages_and_do_not_repair_critical_digits():
    metrics = bench.page_metrics("Дело А50-001/2024", "")
    assert metrics["cer"]["rate"] == metrics["wer"]["rate"] == 1
    assert metrics["digit_error_rate"]["rate"] == 1
    assert bench.contains_value("Итого: 80 000 рублей", "80000")
    assert bench.contains_value("Дата 7 октября 2021 года.", "7 октября 2021 года")
    assert bench.contains_value("Дело №АКПИ18-67", "АКПИ18-67")
    assert not bench.contains_value("ИНН: 00123", "123")
    assert not bench.contains_value("Дело A50-001/2024", "А50-001/2024")
    assert bench.page_metrics("12", "1234")["digit_error_rate"]["rate"] == 1


def corpus_fixture(root):
    root.mkdir()
    with pymupdf.open() as pdf:
        pdf.new_page(width=100, height=100)
        pdf.save(root / "document.pdf")
    doc = {"id": "d1", "path": "document.pdf", "pages": 1,
           "sha256": bench.sha(root / "document.pdf"), "group_id": "case-1",
           "split": "independent-pilot", "stratum": "published-scan"}
    page = {"id": "d1-p1", "document_id": "d1", "page": 1,
            **{k: doc[k] for k in ("group_id", "split", "stratum")}}
    manifest = {"schema": "energo-ocr-corpus/1", "documents": [doc], "pages": [page],
                "render": {"dpi": 300, "colorspace": "gray", "alpha": False}}
    bench.save(root / "manifest.json", manifest)
    (root / "reference.txt").write_text("Дело 00123")
    annotation = {"schema": "energo-ocr-annotations/1", "provenance": "fixture", "human_review": "pending",
                  "pages": [{"id": "d1-p1", "reference": "reference.txt",
                             "reference_sha256": bench.sha(root / "reference.txt"),
                             "fields": [{"field": "case", "state": "present", "surface": "00123",
                                         "quote": "Дело 00123"}]}]}
    bench.save(root / "annotations.json", annotation)
    refreeze(root)
    return root


def refreeze(root):
    bench.save(root / "protocol.json", {"corpus_sha256": bench.sha(root / "manifest.json"),
                                        "annotations_sha256": bench.sha(root / "annotations.json"),
                                        "limitations": ["fixture"]})


def test_run_never_reads_annotations_and_failure_stays_in_denominator(tmp_path, monkeypatch):
    corpus = corpus_fixture(tmp_path / "corpus")
    original_read = bench.read

    def fail_recognition(path):
        raise TimeoutError("expected test failure")

    def inference_read(path):
        assert Path(path).name not in {"annotations.json", "reference.txt"}
        return original_read(path)

    monkeypatch.setattr(bench, "prepare_engine", lambda *a: (fail_recognition, {"engine": "fixture"}))
    monkeypatch.setattr(bench, "read", inference_read)
    bench.run(corpus, tmp_path / "run", "fixture", None, None)
    monkeypatch.setattr(bench, "read", original_read)
    report = bench.evaluate(corpus, [tmp_path / "run"], tmp_path / "evaluation")
    summary = report["engines"]["fixture"]["summary"]
    assert summary["pages"] == summary["failed"] == 1
    assert summary["cer"]["micro"] == 1
    assert summary["value_retention"] == {"retained": 0, "total": 1}
    with pytest.raises(ValueError, match="exists"):
        bench.run(corpus, tmp_path / "run", "fixture", None, None)
    (tmp_path / "run/predictions.jsonl").write_text("{}\n")
    with pytest.raises(ValueError, match="Modified predictions"):
        bench.evaluate(corpus, [tmp_path / "run"], tmp_path / "tampered")


@pytest.mark.parametrize("mutation", ["document", "reference", "duplicate", "path", "split"])
def test_frozen_corpus_rejects_tampering_and_split_leakage(tmp_path, mutation):
    root = corpus_fixture(tmp_path / "corpus")
    manifest = bench.read(root / "manifest.json")
    if mutation == "document":
        (root / "document.pdf").write_bytes(b"changed")
    elif mutation == "reference":
        (root / "reference.txt").write_text("changed")
    elif mutation == "duplicate":
        manifest["pages"].append(manifest["pages"][0])
    elif mutation == "path":
        manifest["documents"][0]["path"] = "../private.txt"
    elif mutation == "split":
        manifest["documents"].append(manifest["documents"][0] | {"id": "copy", "split": "train"})
    bench.save(root / "manifest.json", manifest)
    refreeze(root)
    with pytest.raises(ValueError):
        m, p, _ = bench.load_corpus(root)
        bench.load_annotations(root, m, p)


def test_different_rasters_cannot_be_reported_as_a_paired_comparison(tmp_path, monkeypatch):
    root = corpus_fixture(tmp_path / "corpus")
    for name in ("first", "second"):
        monkeypatch.setattr(bench, "prepare_engine", lambda *a: (lambda path: [], {"engine": name}))
        bench.run(root, tmp_path / name, name, None, None)
    path = tmp_path / "second/predictions.jsonl"
    row = json.loads(path.read_text())
    row["image_sha256"] = "different-render"
    path.write_text(json.dumps(row) + "\n")
    state = bench.read(tmp_path / "second/manifest.json")
    state["predictions_sha256"] = bench.sha(path)
    bench.save(tmp_path / "second/manifest.json", state)
    with pytest.raises(ValueError, match="Different raster"):
        bench.evaluate(root, [tmp_path / "first", tmp_path / "second"], tmp_path / "comparison")
