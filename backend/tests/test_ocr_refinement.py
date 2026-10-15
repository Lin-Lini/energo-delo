"""Recovery must reduce missing facts without accepting competing facts or losing boxes."""

import hashlib
import re

import pymupdf
import pytest
from app.domain import Evidence, ExtractedField, ExtractionResult, Issue, PageText, SourceWord
from app.extraction.court import extract_court, primary_text
from app.ocr_refinement import Reading, candidates, read_region, refine_court, resolve
from app.source_index import occurrences
from app.store import RevisionConflict, Store


def reading(text, score=0.96):
    return Reading(
        page=PageText(
            number=1,
            text=text,
            method="ocr",
            words=[
                SourceWord(start=m.start(), end=m.end(), box=(0.1 + i * 0.02, 0.2, 0.119 + i * 0.02, 0.21))
                for i, m in enumerate(re.finditer(r"\S+", text))
            ],
        ),
        scores=[score for _ in re.finditer(r"\S+", text)],
    )


def header(day="07.09.2027", number="2-394/2027"):
    return f"Выдан органом: суд по делу № {number} от {day}. Решение вступило в силу 01.10.2027."


def pending():
    page = reading(
        "Исполнительный лист "
        + header(day="")
        + " Должником по исполнительному документу является: физическое лицо "
        "Сидоров Иван Петрович, род. 03.05.1980. Орган (должностное лицо), РЕШИЛ: "
        "Взыскать с Сидорова Ивана Петровича задолженность 500 руб."
    ).page
    page.method, page.confidence = "text", 1
    return extract_court([page], "new.pdf")


def test_recovers_only_missing_act_date_keeps_conflicts_and_source_offsets():
    result = pending()
    result.issues.append(Issue(code="conflicting_identifier", field="инн", message="Конфликт ИНН"))
    before = primary_text(result.pages[0].text)
    calls = []

    def reader(*args):
        calls.append(args)
        return reading(header())

    refine_court("unrelated-name.pdf", result, reader=reader)
    assert result.fields["дело_дата"].value == "2027-09-07"
    assert result.fields["дело_дата"].evidence.method == "ocr_region_consensus"
    assert any(i.code == "conflicting_identifier" for i in result.issues)
    assert not any(i.code == "missing_required_field" and i.field == "дело_дата" for i in result.issues)
    assert primary_text(result.pages[0].text) == before
    page = result.pages[0]
    quote = result.fields["дело_дата"].evidence.quote
    assert quote == "07.09.2027"
    assert list(occurrences(page.text, quote))
    assert all(page.text[w.start : w.end].strip() for w in page.words)
    assert len(calls) <= 5


@pytest.mark.parametrize("other", [header("08.09.2027"), header(number="2-395/2027")])
def test_conflicting_date_or_case_does_not_get_voted_away(other):
    result = pending()
    counter = iter([reading(header()), reading(other), reading(header())])
    refine_court("new.pdf", result, reader=lambda *_: next(counter))
    assert result.fields["дело_дата"].value is None


def test_issue_date_and_unreadable_year_never_substitute_for_act_date():
    assert "дело_дата" not in candidates(
        reading("Выдан: 07.09.2027 по делу № 2-394/2027 от 07.09.20"), "case", True
    )
    assert "дело_дата" not in candidates(
        reading("Выдан: 07.09.2027. Решение вступило в силу 01.10.2027."), "case", True
    )


def test_single_read_needs_both_close_reads_and_no_extra_dates():
    def zoom(*_):
        return reading("07.09.2027 08.09.2027")

    assert resolve([reading(header()), reading("повреждение")], "дело_дата", "case", True, zoom) is None
    assert resolve([reading(header(), 0.4)] * 2, "дело_дата", "case", True, zoom) is None


def test_weak_merged_word_needs_two_strong_close_reads():
    base = reading(header(), 0.7)
    assert resolve([base], "дело_дата", "case", True, lambda *_: reading("07.09.2027", 0.96))[2] == 0.96
    calls = iter([reading("07.09.2027", 0.96), reading("08.09.2027", 0.96)])
    assert resolve([base], "дело_дата", "case", True, lambda *_: next(calls)) is None


def test_timeout_and_human_blank_keep_original_facts():
    result = pending()
    before = result.model_dump()

    def fail(*_):
        raise RuntimeError("OCR timeout")

    refine_court("new.pdf", result, reader=fail)
    assert result.model_dump() == before
    result.fields["дело_дата"].evidence = Evidence(method="human")
    refine_court("new.pdf", result, reader=lambda *_: reading(header()))
    assert result.fields["дело_дата"].value is None


def test_fee_requires_unique_explicit_currency_without_negation():
    for text in (
        "Госпошлина в размере 4000 USD",
        "Госпошлина в размере -4000 руб.",
        "Не подлежит взысканию госпошлина 4000 руб.",
        "Госпошлина 4000 руб. Госпошлина 5000 руб.",
    ):
        assert not candidates(reading(text), "fee", False)
    assert (
        candidates(reading("Государственная пошлина в размере 4000 руб."), "fee", False)["дз_пошлина"][0]
        == 4000
    )


@pytest.mark.parametrize("rotation", [0, 90])
def test_region_maps_border_and_rotation_back_to_displayed_page(tmp_path, monkeypatch, rotation):
    path = tmp_path / "region.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=200, height=400)
        page.set_rotation(rotation)
        pdf.save(path)
    import app.ocr_refinement as module

    def ocr(image, psm, width, height, **_):
        return "WORD", [SourceWord(start=0, end=4, box=(0.2, 0.2, 0.5, 0.5))], [0.96]

    monkeypatch.setattr(module, "ocr_data", ocr)
    r = read_region(path, 1, (0.2, 0.3, 0.8, 0.7), 300, 7, tmp_path / "cache")
    box = r.page.words[0].box
    assert 0.2 <= box[0] < box[2] <= 0.8
    assert 0.3 <= box[1] < box[3] <= 0.7
    assert r.page.text == "WORD"
    monkeypatch.setattr(module, "ocr_data", lambda *_a, **_k: pytest.fail("Cache miss"))
    assert read_region(path, 1, (0.2, 0.3, 0.8, 0.7), 300, 7, tmp_path / "cache") == r


def registered(tmp_path):
    path = tmp_path / "original.pdf"
    path.write_bytes(b"%PDF-test-immutable")
    store = Store(tmp_path / "runtime")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    doc_id, _ = store.add_document(path.name, path, digest, store.create_batch())
    result = ExtractionResult(
        document_type="execution_writ",
        table="ocr",
        fields={"дело_дата": ExtractedField()},
        issues=[Issue(code="missing_required_field", field="дело_дата", message="Дата отсутствует")],
    )
    store.finish(doc_id, result)
    return store, doc_id, digest, result


def test_refresh_keeps_first_result_records_diff_and_rejects_stale_writer(tmp_path):
    store, doc_id, digest, result = registered(tmp_path)
    before = store.get(doc_id)
    result.fields["дело_дата"] = ExtractedField(value="2027-09-07", status="extracted")
    store.refresh_unreviewed(doc_id, result, 0, digest)
    saved = store.get(doc_id)
    assert saved["revision"] == 1 and saved["path"] == before["path"]
    assert saved["audit"][0]["payload"]["дело_дата"]["after"] == "2027-09-07"
    with store.connect() as db:
        import json

        original = json.loads(
            db.execute("SELECT original_result FROM documents WHERE id=?", (doc_id,)).fetchone()[0]
        )
    assert original == before["result"]
    with pytest.raises(RevisionConflict):
        store.refresh_unreviewed(doc_id, result, 0, digest)
    assert store.get(doc_id) == saved


@pytest.mark.parametrize("confirmed", [False, True])
def test_refresh_never_replaces_manual_work_or_confirmation(tmp_path, confirmed):
    store, doc_id, digest, result = registered(tmp_path)
    store.update(doc_id, result, {}, confirmed, 0)
    before = store.get(doc_id)
    with pytest.raises(ValueError, match="редактировался"):
        store.refresh_unreviewed(doc_id, result, 1, digest)
    assert store.get(doc_id) == before


def test_cli_preview_is_local_and_apply_is_idempotent(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "reprocess_local", Path(__file__).parents[2] / "scripts/reprocess_local.py"
    )
    reprocess_local = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reprocess_local)

    store, doc_id, _, result = registered(tmp_path)
    result.fields["дело_дата"] = ExtractedField(value="2027-09-07", status="extracted")

    def process(_path, _name, config):
        assert config.model_provider == "local" and not config.auto_mail
        return result

    monkeypatch.setattr(reprocess_local, "process_file", process)
    before = store.get(doc_id)
    args = (store.directory, tmp_path / "cache")
    preview = reprocess_local.run(*args, tmp_path / "preview.json")
    assert preview["documents"][0]["status"] == "proposed"
    assert store.get(doc_id) == before
    applied = reprocess_local.run(*args, tmp_path / "applied.json", apply=True)
    assert applied["applied"] == 1
    saved = store.get(doc_id)
    again = reprocess_local.run(*args, tmp_path / "again.json", apply=True)
    assert again["applied"] == 0 and store.get(doc_id) == saved
