import importlib.util
import json
from pathlib import Path

import pymupdf
import pytest
from app.pdf_reader import OcrOptions, ocr_cache_path

MODULE = Path(__file__).parents[2] / "scripts/research.py"
spec = importlib.util.spec_from_file_location("research", MODULE)
research = importlib.util.module_from_spec(spec)
spec.loader.exec_module(research)


def test_cache_separates_ocr_controls_and_forced_mode(tmp_path):
    source = tmp_path / "page.pdf"
    source.write_bytes(b"same document")
    paths = {ocr_cache_path(source, tmp_path, False, options) for options in research.PROFILES.values()}
    paths.add(ocr_cache_path(source, tmp_path, True, OcrOptions()))
    paths.add(ocr_cache_path(source, tmp_path, False))
    assert len(paths) == len(research.PROFILES) + 2
    assert ocr_cache_path(source, None, False) is None


@pytest.mark.parametrize("options", [{"dpi": 1200}, {"psm": 0}, {"psm": "6"}, {"unknown": True}])
def test_invalid_ocr_options_fail_before_recognition(options):
    with pytest.raises(ValueError):
        OcrOptions(**options)


def test_duplicate_or_related_inputs_cannot_leak_across_splits():
    a = {"file": "a.pdf", "group_id": "case-1", "sha256": "abc", "split": "development"}
    with pytest.raises(ValueError, match="cross"):
        research.validate_manifest([a, a | {"file": "b.xml", "sha256": "def", "split": "test"}])
    with pytest.raises(ValueError, match="cross"):
        research.validate_manifest([a, a | {"file": "copy.pdf", "group_id": "case-2", "split": "test"}])
    with pytest.raises(ValueError, match="Duplicate"):
        research.validate_manifest([a, a])


def test_development_manifest_keeps_fssp_representations_together():
    entries = research.dataset_inputs(includes=["fssp/O_IP_ACT_END_END/fssp_001.*"])
    assert len(entries) == 2
    assert len({e["group_id"] for e in entries}) == 1
    assert {e["split"] for e in entries} == {"development"}


def make_run(path, actual, *, failed=False, input_hash="abc", reference_hash="labels"):
    path.mkdir()
    inputs = [
        {"file": "a.pdf", "path": "a.pdf", "group_id": "case-a", "sha256": input_hash, "split": "development"}
    ]
    correct = not failed and actual == "0012"
    cell = {
        "file": "a.pdf",
        "group": "ocr",
        "field": "инн",
        "expected": "0012",
        "actual": actual,
        "correct": correct,
        "critical": True,
        "evidence": {"quote": '<script>alert("X")</script>'},
        "status": "missing" if failed else "extracted",
    }
    prediction = {"file": "a.pdf", "sha256": input_hash}
    prediction.update({"error": "timeout"} if failed else {"result": {"fields": {}}})
    (path / "predictions.jsonl").write_text(json.dumps(prediction) + "\n")
    report = {
        "reference_sha256": reference_hash,
        "cells": [cell],
        "groups": {},
        "inference": {"documents": 1, "succeeded": int(not failed), "failed": int(failed), "seconds": 1},
        "classification": {},
        "triage": {},
        "limitations": [],
    }
    research.write_json(path / "evaluation.json", report)
    manifest = {
        "schema": research.SCHEMA,
        "state": "completed",
        "inputs": inputs,
        "dataset_sha256": research.digest(inputs),
        "settings": {"profile": "test"},
        "artifacts": {
            name: research.file_hash(path / name) for name in ("evaluation.json", "predictions.jsonl")
        },
    }
    research.write_json(path / "manifest.json", manifest)


def test_comparison_preserves_leading_zero_regression_and_escapes_html(tmp_path):
    make_run(tmp_path / "a", "0012")
    make_run(tmp_path / "b", "12")
    report = research.compare_runs(tmp_path / "a", tmp_path / "b", tmp_path / "compare")
    assert report["summary"]["regressed"] == report["summary"]["critical_regressions"] == 1
    html = (tmp_path / "compare/comparison.html").read_text()
    assert '<script>alert("X")</script>' not in html
    assert "&lt;script&gt;" in html


def test_failed_run_document_is_a_regression_not_an_omitted_observation(tmp_path):
    make_run(tmp_path / "a", "0012")
    make_run(tmp_path / "b", None, failed=True)
    result = research.compare_runs(tmp_path / "a", tmp_path / "b", tmp_path / "compare")
    assert result["summary"]["regressed"] == 1
    assert result["document_changes"][0]["after_error"] == "timeout"


@pytest.mark.parametrize("changed", [{"input_hash": "different"}, {"reference_hash": "new-labels"}])
def test_incompatible_comparisons_fail_without_writing_report(tmp_path, changed):
    make_run(tmp_path / "a", "0012")
    make_run(tmp_path / "b", "0012", **changed)
    with pytest.raises(ValueError, match="Cannot compare"):
        research.compare_runs(tmp_path / "a", tmp_path / "b", tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_mutated_results_cannot_be_compared(tmp_path):
    make_run(tmp_path / "a", "0012")
    (tmp_path / "a/predictions.jsonl").write_text("{}\n")
    with pytest.raises(ValueError, match="Modified"):
        research.load_run(tmp_path / "a")


def test_transcripts_require_correct_source_complete_pages_and_provenance(tmp_path):
    with pymupdf.open() as pdf:
        pdf.new_page()
        pdf.new_page()
        pdf.save(tmp_path / "a.pdf")
    entries = [{"file": "a.pdf", "path": "a.pdf", "sha256": research.file_hash(tmp_path / "a.pdf")}]
    doc = {
        "file": "a.pdf",
        "sha256": entries[0]["sha256"],
        "pages": [{"number": 1, "text": "A"}, {"number": 2, "text": "B"}],
    }
    data = {"provenance": "human-corrected", "documents": [doc]}
    path = tmp_path / "transcripts.json"
    research.write_json(path, data)
    result = research.load_transcripts(path, entries, tmp_path)
    assert len(result["pages"]["a.pdf"]) == 2
    doc["pages"].pop()
    research.write_json(path, data)
    with pytest.raises(ValueError, match="pages"):
        research.load_transcripts(path, entries, tmp_path)
    doc["sha256"] = "wrong"
    research.write_json(path, data)
    with pytest.raises(ValueError, match="hash"):
        research.load_transcripts(path, entries, tmp_path)


def test_research_persists_predictions_before_opening_labels(tmp_path, monkeypatch):
    output = tmp_path / "run"
    monkeypatch.setattr(research, "engine_snapshot", lambda: {"engine": "test"})
    monkeypatch.setattr(research, "source_snapshot", lambda root: {"commit": "test"})
    monkeypatch.setattr(
        research,
        "infer_entry",
        lambda entry, **kwargs: {k: entry[k] for k in ("file", "sha256")} | {"error": "declared failure"},
    )
    original = research.evaluate_predictions

    def evaluate(entries, root):
        saved = [json.loads(line) for line in (output / "predictions.jsonl").read_text().splitlines()]
        assert saved == entries
        assert all("error" in e for e in entries)
        return original(entries, root)

    monkeypatch.setattr(research, "evaluate_predictions", evaluate)
    report = research.run_experiment(output, includes=["ocr/orders_scan/ocr_001.pdf"])
    assert report["inference"]["failed"] == 1
    assert report["groups"]["ocr"]["normalized_correct"] == 0
    assert report["classification"]["accuracy"] == 0
    with pytest.raises(FileExistsError):
        research.run_experiment(output, includes=["ocr/orders_scan/ocr_001.pdf"])


def test_source_archive_preserves_snapshot_and_rejects_changed_code(tmp_path):
    import zipfile

    source = tmp_path / "source"
    source.mkdir()
    (source / "example.py").write_text("version = 1\n")
    snapshot = {"files": {"example.py": research.file_hash(source / "example.py")}}
    out = tmp_path / "run"
    out.mkdir()
    research.archive_source(out, snapshot, source)
    with zipfile.ZipFile(out / "source.zip") as archive:
        assert archive.namelist() == ["example.py"]
        assert archive.read("example.py") == b"version = 1\n"
    (source / "example.py").write_text("version = 2\n")
    changed = tmp_path / "changed"
    changed.mkdir()
    with pytest.raises(ValueError, match="Source changed"):
        research.archive_source(changed, snapshot, source)
