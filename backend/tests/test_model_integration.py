import json
from pathlib import Path

import httpx
import pytest
from app.config import ROOT, Settings
from app.domain import ExtractedField, ExtractionResult, PageText
from app.main import create_app
from app.model import ModelAdapter, semantic_support, supported
from app.model_client import ModelClient, ModelError
from app.model_config import load_models
from fastapi.testclient import TestClient


def registry(tmp_path: Path, profile="proxy-gpt-oss") -> Path:
    path = tmp_path / "models.toml"
    text = (ROOT / "config/models.example.toml").read_text()
    path.write_text(text.replace('active_profile = "local"', f'active_profile = "{profile}"'))
    (tmp_path / "secrets.local.toml").write_text('[tokens]\nproxyapi = "PRIVATE_TEST_TOKEN"\n')
    return path


def config(tmp_path: Path, profile="proxy-gpt-oss") -> Settings:
    return Settings.from_model_config(
        registry(tmp_path, profile),
        runtime_dir=tmp_path / "runtime",
        cache_dir=tmp_path / "cache",
    )


def reply(content, **extra):
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": json.dumps(content)}, **extra}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 40, "total_tokens": 140},
        },
        request=httpx.Request("POST", "https://api.proxyapi.ru/v1/chat/completions"),
    )


def result():
    return ExtractionResult(
        table="ocr",
        document_type="court_order",
        fields={"инн": ExtractedField(), "фио": ExtractedField(value="Локальный результат")},
        pages=[PageText(number=1, text="Должник Примеров. ИНН 001234567890")],
    )


def test_verbatim_iso_date_has_source_support_without_reconstructing_a_date():
    assert supported("2024-09-01", "DocDate: 2024-09-01")
    assert not supported("2024-09-01", "DocDate: 12024-09-01")


def test_verified_expense_does_not_require_a_manual_model_review(tmp_path, monkeypatch):
    document = ExtractionResult(
        table="xml",
        document_type="fssp",
        fields={"rub_post": ExtractedField()},
        pages=[PageText(number=1, text="Почтовые расходы 125 руб.")],
    )
    monkeypatch.setattr(
        httpx.Client,
        "post",
        lambda *a, **k: reply(
            {
                "fields": {
                    "rub_post": {"value": 125, "page": 1, "quote": "Почтовые расходы 125 руб."},
                }
            }
        ),
    )
    output = ModelAdapter(config(tmp_path)).enrich(document)
    assert output.fields["rub_post"].status == "extracted"
    assert output.fields["rub_post"].evidence.method == "llm+verified_rule"
    assert output.model_run["automatic_acceptances"] == 1


def test_profiles_switch_without_changing_code(tmp_path):
    path = registry(tmp_path)
    gpt = Settings.from_model_config(path)
    qwen = Settings.from_model_config(path, "proxy-qwen")
    local = Settings.from_model_config(path, "local")
    assert gpt.model_name == "openai/gpt-oss-120b"
    assert qwen.model_name == "qwen/qwen3.6-35b-a3b"
    assert gpt.model_base_url == qwen.model_base_url == "https://api.proxyapi.ru/v1"
    assert local.model_provider == "local" and not local.model_api_key
    assert "PRIVATE_TEST_TOKEN" not in repr(gpt)
    assert "PRIVATE_TEST_TOKEN" not in gpt.model_dump_json()
    assert "PRIVATE_TEST_TOKEN" not in repr(load_models(path))


@pytest.mark.parametrize(
    "change",
    [
        ('active_profile = "local"', 'active_profile = "missing"'),
        ("https://api.proxyapi.ru/v1", "http://remote.example/v1"),
        ("https://api.proxyapi.ru/v1", "https://user:PRIVATE_TEST_TOKEN@api.proxyapi.ru/v1"),
        ("version = 1", "version = 2"),
        ("retries = 1", "retries = 10"),
        ('model = "local-rules"', 'model = "local-rules"\napi_key = "PRIVATE_TEST_TOKEN"'),
    ],
)
def test_invalid_configuration_is_explicit_and_sanitized(tmp_path, change):
    path = registry(tmp_path, "local")
    path.write_text(path.read_text().replace(*change))
    with pytest.raises(ValueError) as error:
        load_models(path)
    assert "PRIVATE_TEST_TOKEN" not in str(error.value)


def test_missing_token_never_sends_request(tmp_path, monkeypatch):
    cfg = config(tmp_path)
    cfg.model_api_key = ""
    monkeypatch.setattr(httpx.Client, "post", lambda *a, **k: pytest.fail("HTTP called without credentials"))
    assert not ModelClient(cfg).configured
    output = ModelAdapter(cfg).enrich(result())
    assert output.model_run["error"] == "not_configured"
    assert output.fields["фио"].value == "Локальный результат"
    assert ModelClient(cfg).check()["available"] is False


def test_proxy_payload_and_grounding(tmp_path, monkeypatch):
    cfg = config(tmp_path)
    calls = []

    def post(client, url, **kwargs):
        calls.append((url, kwargs))
        return reply(
            {
                "fields": {
                    "инн": {"value": "001234567890", "quote": "ИНН 001234567890", "page": 1},
                    "фио": {"value": "Подмена", "quote": "Подмена", "page": 1},
                }
            }
        )

    monkeypatch.setattr(httpx.Client, "post", post)
    output = ModelAdapter(cfg).enrich(result())
    url, kwargs = calls[0]
    assert url == "https://api.proxyapi.ru/v1/chat/completions"
    assert kwargs["headers"]["Authorization"] == "Bearer PRIVATE_TEST_TOKEN"
    assert kwargs["json"]["model"] == "openai/gpt-oss-120b"
    assert kwargs["json"]["reasoning_effort"] == "high"
    assert kwargs["json"]["max_tokens"] == 16000
    assert "temperature" not in kwargs["json"]
    assert json.loads(kwargs["json"]["messages"][1]["content"])["requested_fields"] == ["инн"]
    assert output.fields["инн"].value == "001234567890"
    assert output.fields["инн"].status == "uncertain"
    assert output.fields["фио"].value == "Локальный результат"
    assert output.model_run["accepted"] == output.model_run["rejected"] == 1
    assert output.model_run["usage"]["total_tokens"] == 140
    assert "PRIVATE_TEST_TOKEN" not in output.model_dump_json()


def test_partial_identifier_inside_case_number_is_not_accepted(tmp_path, monkeypatch):
    document = result()
    document.fields = {"IdDocNo": ExtractedField()}
    document.pages[0].text = "Документ № АБ-123/2024"
    monkeypatch.setattr(
        httpx.Client,
        "post",
        lambda *a, **k: reply(
            {
                "fields": {
                    "IdDocNo": {"value": "123/2024", "quote": "№ АБ-123/2024", "page": 1},
                }
            }
        ),
    )
    output = ModelAdapter(config(tmp_path)).enrich(document)
    assert output.fields["IdDocNo"].value is None
    assert output.model_run["rejected"] == 1


def test_grounded_candidate_still_needs_format_validation(tmp_path, monkeypatch):
    document = result()
    document.fields = {"дз_осн": ExtractedField()}
    document.pages[0].text = "Долг 10000000000001 рублей"
    monkeypatch.setattr(
        httpx.Client,
        "post",
        lambda *a, **k: reply(
            {
                "fields": {
                    "дз_осн": {"value": "10000000000001", "quote": "Долг 10000000000001 рублей", "page": 1},
                }
            }
        ),
    )
    output = ModelAdapter(config(tmp_path)).enrich(document)
    assert output.fields["дз_осн"].value is None
    assert output.model_run["accepted"] == 0
    assert output.issues[-1].code == "model_invalid_value"


@pytest.mark.parametrize(
    "field,value,quote,accepted",
    [
        ("rub_post", 500, "Общая сумма взыскания 500 рублей", False),
        ("rub_post", 500, "Почтовые расходы 500 рублей", True),
        ("rub_peni", 0, "Остаток неосновного долга 0 р.", False),
        ("rub_peni", 0, "Пени 0 рублей", True),
        ("rub_deb", 500, "Сумма долга 500 рублей", False),
        ("rub_deb", 500, "Основной долг 500 рублей", True),
        ("rub_deb", 500, "Задолженность за энергию и госпошлина 500 рублей", False),
        ("date_start", "2025-01-01", "Судебный приказ от 01.01.2025", False),
        ("date_start", "2025-01-01", "За период с 01.01.2025 по 01.02.2025", True),
        ("date_end", "2025-01-01", "За период с 01.01.2025 по 01.02.2025", False),
        ("date_end", "2025-02-01", "За период с 01.01.2025 по 01.02.2025", True),
        ("date_start", "2025-01-01", "Пени за период с 01.01.2025 по 01.02.2025", False),
    ],
)
def test_explicit_field_meaning_is_required(field, value, quote, accepted):
    assert semantic_support(field, value, quote) is accepted


def test_malformed_source_date_is_not_repaired_by_substring():
    assert not supported("2021-11-01", "с 01.11.20217 по")


def test_semantic_mismatch_is_rejected_even_with_real_quote(tmp_path, monkeypatch):
    document = result()
    document.fields = {"rub_post": ExtractedField()}
    document.pages[0].text = "Общая сумма взыскания 500 рублей"
    monkeypatch.setattr(
        httpx.Client,
        "post",
        lambda *a, **k: reply(
            {
                "fields": {
                    "rub_post": {"value": 500, "quote": document.pages[0].text, "page": 1},
                }
            }
        ),
    )
    output = ModelAdapter(config(tmp_path)).enrich(document)
    assert output.fields["rub_post"].value is None
    assert output.issues[-1].code == "model_semantic_mismatch"
    assert output.model_run["rejected"] == 1


@pytest.mark.parametrize("value", [True, "   "])
def test_boolean_and_blank_candidates_are_not_extracted_facts(tmp_path, monkeypatch, value):
    document = result()
    document.fields = {"дз_осн": ExtractedField()}
    document.pages[0].text = "Основной долг 1 рубль"
    monkeypatch.setattr(
        httpx.Client,
        "post",
        lambda *a, **k: reply(
            {
                "fields": {
                    "дз_осн": {"value": value, "quote": document.pages[0].text, "page": 1},
                }
            }
        ),
    )
    output = ModelAdapter(config(tmp_path)).enrich(document)
    assert output.fields["дз_осн"].value is None
    assert output.model_run["status"] == "failed"


def test_yandex_project_auth_and_closed_schema(tmp_path, monkeypatch):
    cfg = config(tmp_path, "yandex-alice")
    assert not ModelClient(cfg).configured  # placeholders cannot be submitted
    cfg.model_project = "folder-test"
    cfg.model_name = "gpt://folder-test/aliceai-llm"
    cfg.model_api_key = "YANDEX_PRIVATE_TOKEN"
    calls = []

    def post(client, url, **kwargs):
        calls.append(kwargs)
        return reply({"fields": {"инн": None}}, finish_reason="stop")

    monkeypatch.setattr(httpx.Client, "post", post)
    output = ModelAdapter(cfg).enrich(result())
    headers = calls[0]["headers"]
    assert headers == {"Authorization": "Api-Key YANDEX_PRIVATE_TOKEN", "OpenAI-Project": "folder-test"}
    schema = calls[0]["json"]["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["fields"]["additionalProperties"] is False
    assert schema["properties"]["fields"]["required"] == ["инн"]
    assert output.model_run["accepted"] == 0


@pytest.mark.parametrize("status,attempts", [(401, 1), (403, 1), (400, 1), (429, 2), (503, 2)])
def test_bounded_retries_and_no_provider_error_leak(tmp_path, monkeypatch, status, attempts):
    cfg = config(tmp_path)
    calls = []

    def post(*args, **kwargs):
        calls.append(1)
        return httpx.Response(status, text="PRIVATE_TEST_TOKEN raw document and provider error")

    monkeypatch.setattr(httpx.Client, "post", post)
    monkeypatch.setattr("app.model_client.time.sleep", lambda seconds: None)
    output = ModelAdapter(cfg).enrich(result())
    assert len(calls) == attempts
    assert output.model_run["error"] == f"http_{status}"
    assert output.fields["инн"].value is None
    assert "PRIVATE_TEST_TOKEN" not in output.model_dump_json()


def test_timeout_not_retried(tmp_path, monkeypatch):
    calls = []

    def post(*args, **kwargs):
        calls.append(1)
        raise httpx.ReadTimeout("PRIVATE_TEST_TOKEN")

    monkeypatch.setattr(httpx.Client, "post", post)
    output = ModelAdapter(config(tmp_path)).enrich(result())
    assert len(calls) == 1
    assert output.model_run["error"] == "timeout"


@pytest.mark.parametrize("finish_reason", ["length", "content_filter", "tool_calls"])
def test_incomplete_response_cannot_supply_fields(tmp_path, monkeypatch, finish_reason):
    monkeypatch.setattr(
        httpx.Client, "post", lambda *a, **k: reply({"fields": {}}, finish_reason=finish_reason)
    )
    output = ModelAdapter(config(tmp_path)).enrich(result())
    assert output.model_run["error"] == "incomplete_response"


def test_startup_no_billing_and_explicit_probe(tmp_path, monkeypatch):
    cfg = config(tmp_path)
    calls = []

    def post(*args, **kwargs):
        calls.append(kwargs["json"])
        return reply({"status": "ok"}, finish_reason="stop")

    monkeypatch.setattr(httpx.Client, "post", post)
    with TestClient(create_app(cfg, run_worker=False), base_url="http://127.0.0.1") as client:
        assert client.get("/api/overview").json()["model"]["check"] is None
        assert client.get("/api/settings").json()["model_configured"] is True
        assert calls == []
        assert "PRIVATE_TEST_TOKEN" not in client.get("/api/settings").text
        assert client.request("POST", "/api/models/check").json()["available"] is True
        assert client.get("/api/overview").json()["model"]["check"]["status"] == "connected"
    assert len(calls) == 1
    assert calls[0]["reasoning_effort"] == "low"
    assert "Должник" not in json.dumps(calls)


def test_catalog_and_fully_extracted_document(tmp_path, monkeypatch):
    cfg = config(tmp_path)
    output = result()
    output.fields["инн"].value = "001234567890"
    monkeypatch.setattr(httpx.Client, "post", lambda *a, **k: pytest.fail("No missing fields"))
    assert ModelAdapter(cfg).enrich(output).model_run is None
    monkeypatch.setattr(
        httpx.Client,
        "get",
        lambda *a, **k: httpx.Response(
            200,
            json={"data": [{"id": "qwen/qwen3.6-35b-a3b"}, {"id": "openai/gpt-oss-120b"}]},
        ),
    )
    assert ModelClient(cfg).list_models()[0] == "openai/gpt-oss-120b"
    monkeypatch.setattr(httpx.Client, "get", lambda *a, **k: httpx.Response(403, text="PRIVATE_TEST_TOKEN"))
    with pytest.raises(ModelError, match="http_403"):
        ModelClient(cfg).list_models()


@pytest.mark.parametrize(
    "profile,model",
    [
        ("proxy-qwen-122b", "qwen/qwen3.5-122b-a10b"),
        ("proxy-qwen-397b", "qwen/qwen3.5-397b-a17b"),
    ],
)
def test_larger_qwen_profiles_preserve_the_transport_and_privacy_contract(tmp_path, profile, model):
    cfg = config(tmp_path, profile)
    assert cfg.model_name == model
    assert cfg.model_base_url == "https://api.proxyapi.ru/v1"
    assert cfg.model_prompt_variant == "qwen"
    assert cfg.model_max_chars == 90000 and cfg.model_max_tokens == 16000
    assert "PRIVATE_TEST_TOKEN" not in cfg.model_dump_json()
    app = create_app(cfg, run_worker=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/api/evaluation", params={"profile": profile}).status_code == 200
