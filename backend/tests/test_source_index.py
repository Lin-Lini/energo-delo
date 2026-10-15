"""Source navigation must never pick an arbitrary duplicate or a stale text version."""

import hashlib
from io import BytesIO

import pymupdf
import pytest
from app.config import Settings
from app.copilot import build_context
from app.domain import ExtractionResult, PageText, SourceWord
from app.main import create_app
from app.pdf_reader import read_pdf, render_page
from app.source_index import occurrences, text_hash
from fastapi.testclient import TestClient
from PIL import Image


@pytest.fixture
def sources(tmp_path):
    path = tmp_path / "source.pdf"
    with pymupdf.open() as pdf:
        for text in [
            "Court reference ALPHA and debt amount 1234 rubles for the current period.",
            "First occurrence TARGET. Other paragraph. Second occurrence TARGET.",
            "Final page: the special payment deadline is 25 October 2026. End of decision.",
        ]:
            page = pdf.new_page()
            page.insert_text((70, 140), text, fontsize=11)
        pdf.save(path)
    cfg = Settings(runtime_dir=tmp_path / "runtime", cache_dir=tmp_path / "cache", auto_mail=False)
    app = create_app(cfg, run_worker=False)
    store = app.state.store
    doc_id, _ = store.add_document(
        path.name, path, hashlib.sha256(path.read_bytes()).hexdigest(), store.create_batch()
    )
    store.finish(doc_id, ExtractionResult(pages=read_pdf(path)))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client, store, doc_id, path, cfg


def test_search_every_page_and_anchor_survives_case_and_line_breaks(sources):
    client, store, doc_id, *_ = sources
    before = store.get(doc_id)
    data = client.post(
        f"/api/documents/{doc_id}/source/search", json={"query": "SPECIAL PAYMENT DEADLINE", "revision": 0}
    ).json()
    assert data["pages_searched"] == 3 and data["total"] == 1
    match = data["matches"][0]
    assert match["page"] == 3
    located = client.post(
        f"/api/documents/{doc_id}/source/locate",
        json={
            "revision": 0,
            **{key: match[key] for key in ("page", "start", "end", "quote", "page_text_sha256")},
        },
    ).json()
    assert located["total"] == 1 and located["matches"][0]["boxes"]
    assert store.get(doc_id) == before
    assert "words" not in client.get(f"/api/documents/{doc_id}").json()["result"]["pages"][0]


def test_repeated_quote_requires_choice_and_explicit_offset_selects_second(sources):
    client, _, doc_id, *_ = sources
    url = f"/api/documents/{doc_id}/source/locate"
    data = client.post(url, json={"revision": 0, "page": 2, "quote": "TARGET"}).json()
    assert data["total"] == 2
    first, second = data["matches"]
    assert first["boxes"] != second["boxes"]
    data = client.post(
        url,
        json={"revision": 0, "page": 2, "quote": "TARGET", "start": second["start"], "end": second["end"]},
    ).json()
    assert data["total"] == 1 and data["matches"][0]["boxes"] == second["boxes"]


def test_pagination_and_unknown_text(sources):
    client, _, doc_id, *_ = sources
    url = f"/api/documents/{doc_id}/source/search"
    data = client.post(url, json={"revision": 0, "query": "TARGET", "offset": 1, "limit": 1}).json()
    assert data["total"] == 2 and len(data["matches"]) == 1 and data["offset"] == 1
    assert client.post(url, json={"revision": 0, "query": "не было в тексте"}).json()["total"] == 0
    assert client.post(url, json={"revision": 0, "query": "   "}).status_code == 422


@pytest.mark.parametrize(
    "payload,code",
    [
        ({"revision": 1, "page": 1, "quote": "ALPHA"}, 409),
        ({"revision": 0, "page": 8, "quote": "ALPHA"}, 404),
        ({"revision": 0, "page": 1, "quote": "ALPHA", "start": 0, "end": 5}, 409),
        ({"revision": 0, "page": 1, "quote": "ALPHA", "page_text_sha256": "0" * 64}, 409),
        ({"revision": 0, "page": 1, "quote": "ALPHA", "start": 0}, 422),
    ],
)
def test_stale_or_invalid_anchor_never_highlights(sources, payload, code):
    client, _, doc_id, *_ = sources
    assert client.post(f"/api/documents/{doc_id}/source/locate", json=payload).status_code == code


def test_legacy_geometry_is_read_only_and_refuses_changed_text(sources):
    client, store, doc_id, _, cfg = sources
    row = store.get(doc_id)
    result = ExtractionResult.model_validate(row["result"])
    for page in result.pages:
        page.words = []
    store.finish(doc_id, result)
    before = store.get(doc_id)
    response = client.post(
        f"/api/documents/{doc_id}/source/locate", json={"revision": 0, "page": 1, "quote": "ALPHA"}
    )
    assert response.status_code == 200 and response.json()["matches"][0]["boxes"]
    assert store.get(doc_id) == before
    assert list((cfg.cache_dir / "source-geometry").glob("*.json"))
    result.pages[0].text += " Different stored version."
    store.finish(doc_id, result)
    response = client.post(
        f"/api/documents/{doc_id}/source/locate", json={"revision": 0, "page": 1, "quote": "ALPHA"}
    )
    assert not response.json()["matches"][0]["boxes"]


def test_xml_text_navigation_without_invented_image_boxes(sources):
    client, store, doc_id, path, *_ = sources
    path.unlink()
    response = client.post(
        f"/api/documents/{doc_id}/source/locate", json={"revision": 0, "page": 1, "quote": "ALPHA"}
    ).json()
    assert not response["original_available"] and response["matches"][0]["boxes"] == []
    result = ExtractionResult(pages=[PageText(number=1, text="<sum>500</sum>", method="xml")])
    store.finish(doc_id, result)
    response = client.post(
        f"/api/documents/{doc_id}/source/locate", json={"revision": 0, "page": 1, "quote": "500"}
    ).json()
    assert response["matches"][0]["start"] == 5 and response["matches"][0]["boxes"] == []


@pytest.mark.parametrize("angle", [0, 90, 180, 270])
def test_native_word_boxes_cover_ink_after_rotation_and_crop(tmp_path, angle):
    path = tmp_path / "rotated.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        page.insert_text(
            (150, 220), "TARGET plus enough meaningful characters for the native text layer.", fontsize=10
        )
        page.set_cropbox(pymupdf.Rect(50, 80, 550, 700))
        page.set_rotation(angle)
        pdf.save(path)
    page = read_pdf(path)[0]
    word = next(w for w in page.words if page.text[w.start : w.end] == "TARGET")
    image = Image.open(BytesIO(render_page(path, 1))).convert("L")
    x0, y0, x1, y1 = word.box
    crop = image.crop(
        (int(x0 * image.width), int(y0 * image.height), int(x1 * image.width) + 1, int(y1 * image.height) + 1)
    )
    assert sum(count for count, value in crop.getcolors(crop.width * crop.height) if value < 120) > 60


def test_copilot_retrieves_late_fragment_before_registry_exhausts_budget():
    text = "Вводные сведения. " * 150 + "Срок представления документов — 25 октября."
    result = ExtractionResult(
        pages=[
            PageText(number=1, text="Общие сведения."),
            PageText(number=2, text="Описание обстоятельств."),
            PageText(number=3, text=text),
        ]
    )
    row = {
        "id": "a" * 32,
        "filename": "late.pdf",
        "status": "ready",
        "revision": 7,
        "result": result.model_dump(),
    }
    sources, limited = build_context([row], 4000, "Какой срок представления документов?")
    found = next(s for s in sources if s.kind == "document" and "25 октября" in s.text)
    assert found.page == 3 and found.start > 800 and found.revision == 7
    assert text[found.start : found.end] == found.text and found.page_text_sha256 == text_hash(text)
    assert limited
    assert sum(len(s.model_dump_json()) for s in sources) <= 4000


def test_normalization_retains_original_unicode_offsets():
    text = "  Ёлка\n\t  СУММА 001-02  "
    [(start, end)] = occurrences(text, "елка сумма 001-02")
    assert text[start:end] == "Ёлка\n\t  СУММА 001-02"
    assert list(occurrences(text, "001-2")) == []


def test_source_endpoints_require_auth_and_allow_lawyer_read_only(sources, tmp_path):
    _, store, doc_id, _, cfg = sources
    users = tmp_path / "users.toml"
    users.write_text(
        '[users.owner]\nrole="admin"\ntoken="owner-synthetic-token-1234567890"\n'
        '[users.reader]\nrole="lawyer"\ntoken="reader-synthetic-token-1234567890"\n'
    )
    app = create_app(
        cfg.model_copy(update={"access_enabled": True, "access_users_file": users}), run_worker=False
    )
    with TestClient(app, base_url="http://127.0.0.1") as client:
        url = f"/api/documents/{doc_id}/source/search"
        assert client.post(url, json={"revision": 0, "query": "ALPHA"}).status_code == 401
        headers = {"Authorization": "Bearer reader-synthetic-token-1234567890"}
        assert client.post(url, json={"revision": 0, "query": "ALPHA"}, headers=headers).status_code == 200
        assert (
            client.post(
                url.replace("search", "locate"),
                json={"revision": 0, "page": 1, "quote": "ALPHA"},
                headers=headers,
            ).status_code
            == 200
        )
        assert store.get(doc_id)["revision"] == 0


def test_partial_word_coverage_never_claims_a_full_quote(sources):
    client, store, doc_id, *_ = sources
    result = ExtractionResult(
        pages=[
            PageText(
                number=1, text="ALPHA absent", words=[SourceWord(start=0, end=5, box=(0.1, 0.1, 0.2, 0.2))]
            )
        ]
    )
    store.finish(doc_id, result)
    data = client.post(
        f"/api/documents/{doc_id}/source/locate", json={"revision": 0, "page": 1, "quote": "ALPHA absent"}
    ).json()
    assert data["matches"][0]["boxes"] == []


def test_copilot_does_not_promote_stitched_marker_summary_to_document_quote():
    result = ExtractionResult(pages=[PageText(number=1, text="Вернуть заявителю\n  уплаченную пошлину.")])
    raw = result.model_dump()
    raw["markers"] = [{"quote": "Вернуть заявителю пошлину", "page": 1}]
    row = {"id": "a" * 32, "filename": "source.pdf", "status": "ready", "revision": 0, "result": raw}
    sources, _ = build_context([row], 4000, "Пошлина")
    assert not any(s.text == "Вернуть заявителю пошлину" for s in sources if s.kind == "document")
    raw["fields"] = {
        "fact": {
            "value": "returned",
            "status": "extracted",
            "evidence": {"page": 1, "quote": "Вернуть заявителю уплаченную пошлину."},
        }
    }
    sources, _ = build_context([row], 4000, "Пошлина")
    field_source = next(s for s in sources if s.kind == "document" and s.field == "fact")
    assert field_source.text == raw["pages"][0]["text"][field_source.start : field_source.end]
