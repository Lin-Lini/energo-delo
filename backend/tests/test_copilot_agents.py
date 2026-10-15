import json

import anyio
import pytest
from app.config import ROOT, Settings
from app.copilot import Citation, CopilotError, CopilotRequest, CopilotService, Draft, Source, validate_draft
from app.domain import ExtractedField, ExtractionResult, PageText
from app.integrations.config import CopilotConfig, load_copilot
from app.integrations.gateway import call_connector
from app.integrations.product_server import create_server
from app.main import create_app
from app.model import ModelAdapter
from app.model_client import ModelClient
from app.privacy import mask_texts
from app.privacy_client import PrivacyUnavailable
from app.runtime_keys import runtime_key
from app.store import Store
from app.workflow import DocumentWorkflow
from fastapi.testclient import TestClient
from pydantic import ValidationError


@pytest.fixture
def populated(tmp_path):
    cfg = Settings(runtime_dir=tmp_path, auto_mail=False)
    store = Store(tmp_path)
    path = tmp_path / "source.pdf"
    path.write_bytes(b"fixture")
    doc_id, _ = store.add_document("source.pdf", path, "fixture", store.create_batch())
    result = ExtractionResult(
        document_type="court_order",
        table="ocr",
        pages=[PageText(number=1, text="Иванов Иван Иванович. ИНН 123456789012. Основной долг 500 руб.")],
        fields={
            "фио": ExtractedField(value="Иванов Иван Иванович", status="extracted", confidence=1),
            "инн": ExtractedField(value="123456789012", status="extracted", confidence=1),
            "дз_осн": ExtractedField(value=500, status="uncertain", confidence=0.7),
        },
    )
    store.finish(doc_id, result)
    return cfg, store, doc_id


def test_local_copilot_no_model_no_document_write(populated, monkeypatch):
    cfg, store, doc_id = populated
    monkeypatch.setattr(ModelClient, "complete", lambda *_: pytest.fail("Unexpected model call"))
    service = CopilotService(store, cfg, CopilotConfig())
    before = store.get(doc_id)
    result = service.ask(CopilotRequest(question="Откуда сумма?", document_ids=[doc_id]))
    assert result["mode"] == "local" and "Основной долг" in result["answer"]
    assert store.get(doc_id) == before
    assert service.recent()[0]["id"] == result["id"]
    assert all(a["type"] in {"open_document", "open_mail"} for a in result["actions"])


@pytest.mark.parametrize("question", ["x", "sk-abcdefghijklmnopqrstuvwxyz", "Bearer abcsecret"])
def test_bad_questions_rejected(question):
    with pytest.raises(ValidationError):
        CopilotRequest(question=question, document_ids=["a" * 32])


def test_duplicate_or_traversal_document_ids_rejected():
    for ids in [["a" * 32] * 2, ["../config/secrets.local.toml"]]:
        with pytest.raises(ValidationError):
            CopilotRequest(question="Что проверить?", document_ids=ids)


def test_missing_document_and_concurrency(populated):
    cfg, store, doc_id = populated
    service = CopilotService(store, cfg, CopilotConfig(max_concurrent_requests=1))
    with pytest.raises(CopilotError) as error:
        service.ask(CopilotRequest(question="Что проверить?", document_ids=["f" * 32]))
    assert error.value.status == 404
    service.slots.acquire()
    with pytest.raises(CopilotError) as error:
        service.ask(CopilotRequest(question="Что проверить?", document_ids=[doc_id]))
    assert error.value.status == 429
    service.slots.release()


@pytest.mark.parametrize(
    "draft",
    [
        Draft(answer="Сумма 12", citations=[Citation(source_id="S1", quote="Сумма 123 руб.")]),
        Draft(answer="Сумма есть", citations=[Citation(source_id="other", quote="Сумма 123 руб.")]),
        Draft(answer="Сумма есть", citations=[Citation(source_id="S1", quote="Сумма 124 руб.")]),
        Draft(
            answer="Открой https://evil.example", citations=[Citation(source_id="S1", quote="Сумма 123 руб.")]
        ),
    ],
)
def test_grounding_rejects_fabrication(draft):
    with pytest.raises(ValueError):
        validate_draft(draft, [Source(id="S1", filename="source", kind="document", text="Сумма 123 руб.")])


def test_copilot_masks_model_request_and_restores_answer(populated, monkeypatch):
    cfg, store, doc_id = populated
    cfg = cfg.model_copy(
        update={"model_provider": "openai-compatible", "model_name": "mock", "model_api_key": "private-key"}
    )

    def complete(self, messages, schema):
        text = messages[1]["content"]
        assert all(v not in text for v in ["Иванов Иван Иванович", "123456789012", "private-key"])
        source = next(s for s in json.loads(text)["sources"] if s.get("field") == "инн")
        return json.dumps(
            {
                "answer": "Проверьте реквизит: " + source["text"],
                "citations": [{"source_id": source["id"], "quote": source["text"]}],
            }
        ), {"attempts": 1}

    monkeypatch.setattr(ModelClient, "complete", complete)
    result = CopilotService(store, cfg, CopilotConfig()).ask(
        CopilotRequest(question="Что проверить?", document_ids=[doc_id], use_model=True)
    )
    assert result["mode"] == "model" and "123456789012" in result["answer"]
    assert result["model_run"]["privacy"]["redactions"] > 0
    assert "mapping" not in json.dumps(result["model_run"])


def test_changed_revision_discards_answer(populated, monkeypatch):
    cfg, store, doc_id = populated
    cfg = cfg.model_copy(update={"model_provider": "openai-compatible", "model_name": "mock"})

    def complete(self, messages, schema):
        with store.connect() as db:
            db.execute("UPDATE documents SET revision=revision+1 WHERE id=?", (doc_id,))
        source = json.loads(messages[1]["content"])["sources"][0]
        return json.dumps(
            {
                "answer": "Проверьте источник.",
                "citations": [{"source_id": source["id"], "quote": source["text"]}],
            }
        ), {}

    monkeypatch.setattr(ModelClient, "complete", complete)
    with pytest.raises(CopilotError) as error:
        CopilotService(store, cfg, CopilotConfig()).ask(
            CopilotRequest(question="Что проверить?", document_ids=[doc_id], use_model=True)
        )
    assert error.value.status == 409


def test_privacy_roundtrip_preserves_dates_ids_and_money():
    text = "Иванов Иван Иванович. ИНН 012345678901. Дата рождения 01.02.1990. Долг 1 250,50 руб."
    masked = mask_texts([text])
    assert all(
        s not in masked.texts[0] for s in ["Иванов Иван Иванович", "012345678901", "01.02.1990", "1 250,50"]
    )
    assert masked.restore(masked.texts[0]) == text
    money = next(k for k, v in masked.mapping.items() if "1 250,50" in v["raw"])
    assert masked.restore_value(money) == "1250.50"
    dob = next(k for k, v in masked.mapping.items() if v["raw"] == "01.02.1990")
    assert masked.restore_value(dob) == "1990-02-01"


def test_forged_privacy_placeholders_rejected():
    with pytest.raises(ValueError):
        mask_texts(["[[PII_0001]]"])
    with pytest.raises(ValueError):
        mask_texts(["text"]).restore("[[PII_9999]]")


def test_masking_failure_prevents_extraction_model_call(monkeypatch):
    def unavailable(*args):
        raise PrivacyUnavailable()

    monkeypatch.setattr("app.model.protect", unavailable)
    monkeypatch.setattr(ModelClient, "complete", lambda *_: pytest.fail("Unmasked model call"))
    result = ExtractionResult(
        table="ocr", pages=[PageText(number=1, text="source")], fields={"инн": ExtractedField()}
    )
    result = ModelAdapter(Settings(model_provider="openai-compatible")).enrich(result)
    assert result.model_run["error"] == "privacy_unavailable"


def test_workflow_fixed_stages_and_no_local_model_call(tmp_path):
    result = DocumentWorkflow(Settings(cache_dir=tmp_path)).run(
        ROOT / "data/raw/courts_anonymized/ocr/orders_electronic/ocr_006.pdf", "order.pdf"
    )
    assert [r["node"] for r in result.workflow_trace] == [
        "reader",
        "extractor.rules",
        "reader.refine",
        "legal",
        "extractor.model",
        "verifier",
    ]
    assert result.workflow_trace[4]["status"] == "skipped"
    assert result.fields and result.workflow_trace[0]["source_sha256"]


def test_real_mcp_connectors_and_tool_allowlist():
    config = load_copilot()

    async def verify():
        data, trace = await call_connector(
            config.connectors["guidance"], "search_guidance", {"query": "сумма взыскания"}
        )
        assert trace["status"] == "completed" and data["items"]
        data, trace = await call_connector(
            config.connectors["finance"],
            "check_amounts",
            {"total": "100.00", "components": ["100.01", "0.01"]},
        )
        assert trace["status"] == "completed" and data["exceeds_total"]
        with pytest.raises(ValueError):
            await call_connector(config.connectors["guidance"], "send_email", {})

    anyio.run(verify)


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example",
        "http://localhost:8765",
        "http://127.0.0.1@evil.example",
        "http://:secret@127.0.0.1:8765",
        "http://127.0.0.1:8765/?token=secret",
    ],
)
def test_product_mcp_rejects_unapproved_endpoints(url):
    with pytest.raises(ValueError):
        create_server(url)


def test_a2a_auth_and_real_message(populated):
    cfg, store, doc_id = populated
    app = create_app(cfg, run_worker=False)
    app.state.copilot.config = CopilotConfig()
    with TestClient(app, base_url="http://127.0.0.1") as client:
        card = client.get("/.well-known/agent-card.json")
        assert card.status_code == 200 and card.json()["supportedInterfaces"][0]["protocolVersion"] == "1.0"
        request = {
            "jsonrpc": "2.0",
            "id": "test",
            "method": "SendMessage",
            "params": {
                "message": {
                    "messageId": "test",
                    "role": "ROLE_USER",
                    "parts": [{"text": json.dumps({"question": "Что проверить?", "document_ids": [doc_id]})}],
                }
            },
        }
        assert client.post("/a2a", json=request).status_code == 401
        response = client.post(
            "/a2a",
            headers={
                "A2A-Version": "1.0",
                "Authorization": "Bearer " + runtime_key(cfg.runtime_dir / "keys", "delegation"),
            },
            json=request,
        )
        assert response.status_code == 200 and "error" not in response.json()
        assert "source.pdf" in response.text
        assert store.get(doc_id)["revision"] == 0


def test_copilot_json_limit_before_parsing(populated):
    cfg, _, _ = populated
    with TestClient(create_app(cfg, run_worker=False), base_url="http://127.0.0.1") as client:
        assert client.post("/api/copilot/ask", content=b"x" * (128 * 1024 + 1)).status_code == 413


def test_privacy_service_auth_and_reversible_response(monkeypatch):
    from app import privacy_service

    monkeypatch.setattr(privacy_service, "SERVICE_KEY", "test-key")
    with TestClient(privacy_service.app) as client:
        assert client.post("/v1/mask", json={"texts": ["ИНН 123456789012"]}).status_code == 401
        response = client.post(
            "/v1/mask", headers={"Authorization": "Bearer test-key"}, json={"texts": ["ИНН 123456789012"]}
        )
        assert response.status_code == 200 and "123456789012" not in response.json()["texts"][0]


def test_delegated_output_masks_values_but_preserves_metadata(populated):
    from app.delegation import protected_payload

    cfg, store, doc_id = populated
    row = store.get(doc_id)
    masked = protected_payload(row, cfg)
    assert masked["revision"] == row["revision"]
    assert masked["result"]["fields"]["инн"]["status"] == "extracted"
    assert masked["result"]["fields"]["инн"]["value"].startswith("[[PII_")
    assert masked["result"]["fields"]["дз_осн"]["status"] == "uncertain"
    assert masked["result"]["fields"]["дз_осн"]["value"].startswith("[[PII_")
    text = json.dumps(masked, ensure_ascii=False)
    assert "123456789012" not in text and "Иванов Иван Иванович" not in text
    assert "mapping" not in masked and masked["data_boundary"] == "pseudonymized"


def test_copilot_privacy_failure_prevents_model_call(populated, monkeypatch):
    import app.copilot as copilot
    from app.privacy_client import PrivacyUnavailable

    cfg, store, doc_id = populated
    cfg = cfg.model_copy(update={"model_provider": "openai-compatible", "model_name": "mock"})

    def fail(*_):
        raise PrivacyUnavailable("service_down")

    monkeypatch.setattr(copilot, "protect", fail)
    monkeypatch.setattr(ModelClient, "complete", lambda *_: pytest.fail("Unmasked model request"))
    result = CopilotService(store, cfg, CopilotConfig()).ask(
        CopilotRequest(question="Что проверить?", document_ids=[doc_id], use_model=True)
    )
    assert result["mode"] == "fallback" and result["model_run"]["status"] == "failed"


def test_copilot_numeric_formatting_preserves_value_and_identifier_zeroes():
    source = Source(
        id="S001",
        filename="ocr_005.pdf",
        kind="registry",
        text="Основной долг: 84534.16 руб.; ИНН 012345678901",
    )
    validate_draft(
        Draft(
            answer="ocr_005.pdf: сумма 84 534,16.",
            citations=[Citation(source_id="S001", quote="Основной долг")],
        ),
        [source],
    )
    with pytest.raises(ValueError):
        validate_draft(
            Draft(answer="ИНН 12345678901", citations=[Citation(source_id="S001", quote="Основной долг")]),
            [source],
        )
    with pytest.raises(ValueError):
        validate_draft(
            Draft(
                answer="Долг 84 534,17 руб.", citations=[Citation(source_id="S001", quote="Основной долг")]
            ),
            [source],
        )


@pytest.mark.parametrize("name", ["ИВАНОВ ИВАН ИВАНОВИЧ", "Иванов-Петров Иван Иванович", "Иванов И. И."])
def test_privacy_name_variants(name):
    masked = mask_texts([name])
    assert name not in masked.texts[0]
    assert masked.restore(masked.texts[0]) == name


def test_decimal_tool_detects_one_kopeck_excess():
    from app.integrations.finance_server import check_amounts

    assert check_amounts("100.00", ["100.01"]).exceeds_total


@pytest.mark.parametrize(
    "answer", ["На странице 7 указано взыскание 1250 руб.", "Взыскание 1250 руб., стр. 7."]
)
def test_copilot_can_reference_the_cited_document_page(answer):
    source = Source(id="S001", filename="court.pdf", page=7, kind="document", text="Взыскать 1250 руб.")
    validate_draft(Draft(answer=answer, citations=[Citation(source_id="S001", quote=source.text)]), [source])


@pytest.mark.parametrize(
    "answer",
    [
        "Основной долг 7 рублей.",
        "Долг 7руб.",
        "Взыскать -1250 руб.",
        "Взыскать 1250 руб. на странице 8.",
        "На странице 7 долг 7 руб.",
        "На странице 7руб.",
    ],
)
def test_page_metadata_does_not_support_a_debt_value_or_another_page(answer):
    source = Source(
        id="S001", filename="court.pdf", page=7, kind="document", text="Дело 8. Взыскать 1250 руб."
    )
    with pytest.raises(ValueError):
        validate_draft(
            Draft(answer=answer, citations=[Citation(source_id="S001", quote=source.text)]), [source]
        )


def test_copilot_cannot_name_an_uncited_source_as_its_evidence():
    sources = [
        Source(id="S001", filename="court.pdf", kind="document", text="Взыскать 1250 руб."),
        Source(id="S002", filename="court.pdf", kind="registry", text="Запись реестра"),
    ]
    with pytest.raises(ValueError):
        validate_draft(
            Draft(
                answer="По источнику S002 сумма 1250 руб.",
                citations=[Citation(source_id="S001", quote="Взыскать")],
            ),
            sources,
        )


def test_copilot_resolves_a_localized_reference_only_to_a_cited_source():
    source = Source(id="S002", filename="court.pdf", kind="document", text="Пени 1250 руб.", page=1)
    draft = Draft(
        answer="Пени 1250 руб. (С002).", citations=[{"source_id": "S002", "quote": "Пени 1250 руб."}]
    )
    validate_draft(draft, [source])
    assert draft.answer == "Пени 1250 руб. (S002)."
    with pytest.raises(ValueError, match="Citation is outside"):
        validate_draft(Draft(answer="Источник С003.", citations=draft.citations), [source])
