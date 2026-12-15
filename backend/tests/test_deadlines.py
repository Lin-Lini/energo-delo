"""Calendar boundary examples are counted independently from the implementation."""

import csv
import hashlib
import io
from datetime import date, datetime, timedelta

import pytest
from app.config import Settings
from app.deadlines import DeadlineInput, calculate_deadline, day_info
from app.domain import ExtractionResult
from app.main import create_app
from app.work_items import WorkService
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError


def receipt(**changes):
    return {
        "rule_id": "gpk_order_objection",
        "received_on": "2026-10-14",
        "receipt_note": "Учебное уведомление о вручении, страница 1",
        "timezone": "Europe/Moscow",
        "confirmed": True,
        **changes,
    }


@pytest.mark.parametrize(
    "rule,received,expected,skipped",
    [
        ("gpk_order_objection", "2026-10-14", "2026-10-28", 4),
        ("gpk_order_objection", "2026-12-25", "2027-01-19", 15),
        ("fssp_voluntary", "2026-05-08", "2026-05-18", 5),
        ("gpk_default_cancellation", "2026-03-06", "2026-03-18", 5),
        ("fssp_voluntary", "2027-02-19", "2027-03-01", 5),
        ("fssp_complaint_knowledge", "2027-05-07", "2027-05-24", 7),
        ("fssp_voluntary", "2026-11-03", "2026-11-11", 3),
        ("gpk_order_objection", "2026-10-17", "2026-10-30", 3),
    ],
)
def test_independent_boundary_examples(rule, received, expected, skipped):
    result = calculate_deadline(DeadlineInput(**receipt(rule_id=rule, received_on=received)))
    assert result["due_date"] == expected
    assert result["skipped_days"] == skipped
    assert result["starts_on"] == (date.fromisoformat(received) + timedelta(days=1)).isoformat()
    numbers = [d["number"] for d in result["trace"] if d["counted"]]
    assert numbers == list(range(1, result["counted_days"] + 1))
    assert result["trace"][-1]["date"] == expected and result["trace"][-1]["counted"]


def test_working_saturday_and_transferred_weekday_have_distinct_reasons():
    result = calculate_deadline(DeadlineInput(**receipt(received_on="2027-02-19")))
    assert result["trace"][0]["counted"]
    assert "Рабочая суббота" in result["trace"][0]["reason"]
    assert not next(d for d in result["trace"] if d["date"] == "2027-02-22")["counted"]


@pytest.mark.parametrize("year,working_days", [(2026, 247), (2027, 247)])
def test_federal_calendar_annual_control_total(year, working_days):
    start = date(year, 1, 1)
    assert sum(day_info(start + timedelta(days=n))[0] for n in range(365)) == working_days


def test_regional_nonworking_days_and_timezone_do_not_shift_calendar_date():
    basic = calculate_deadline(DeadlineInput(**receipt()))
    regional = calculate_deadline(
        DeadlineInput(
            **receipt(
                timezone="Asia/Kamchatka",
                additional_nonworking=[{"date": "2026-10-28", "reason": "Учебный региональный акт № 1"}],
            )
        )
    )
    assert basic["due_date"] == "2026-10-28"
    assert regional["due_date"] == "2026-10-29"
    assert regional["due_at"] == "2026-10-29T23:59:59.999999+12:00"
    assert datetime.fromisoformat(regional["due_at"]).hour == 23
    assert next(d for d in regional["trace"] if d["date"] == "2026-10-28")["reason"].endswith("акт № 1")


@pytest.mark.parametrize("received", ["2025-12-31", "2027-12-30", "2028-01-01"])
def test_never_guesses_calendar_outside_verified_years(received):
    with pytest.raises(HTTPException) as error:
        calculate_deadline(DeadlineInput(**receipt(received_on=received)))
    assert error.value.status_code == 422


@pytest.mark.parametrize(
    "changes",
    [
        {"received_on": 1791936000},
        {"received_on": "2026-10-14T00:00:00Z"},
        {"received_on": "2026-02-30"},
        {"rule_id": "any_appeal"},
        {"timezone": "UTC"},
        {"receipt_note": "  "},
        {"additional_nonworking": [{"date": "2026-10-15", "reason": "Акт"}] * 2},
        {"due_date": "2026-01-01"},
    ],
)
def test_rejects_ambiguous_dates_unknown_rules_and_client_computed_output(changes):
    with pytest.raises(ValidationError):
        DeadlineInput(**receipt(**changes))


@pytest.fixture
def deadline_app(tmp_path):
    settings = Settings(runtime_dir=tmp_path / "runtime", cache_dir=tmp_path / "cache", auto_mail=False)
    app = create_app(settings, run_worker=False)
    source = tmp_path / "sample.pdf"
    source.write_bytes(b"educational deadline fixture")
    doc, _ = app.state.store.add_document(
        "deadline-sample.pdf",
        source,
        hashlib.sha256(source.read_bytes()).hexdigest(),
        app.state.store.create_batch(),
    )
    app.state.store.finish(doc, ExtractionResult(document_type="court_order", table="ocr", needs_lawyer=True))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client, app.state.store, doc


def test_preview_is_read_only_and_save_recomputes_persists_audits_exports(deadline_app):
    client, store, doc = deadline_app
    preview = client.post("/api/deadlines/calculate", json=receipt(confirmed=False))
    assert preview.status_code == 200
    assert client.get("/api/legal-tasks").json() == []
    before = store.get(doc)
    rejected = client.post(
        "/api/legal-tasks", json={"document_id": doc, "deadline": receipt(confirmed=False)}
    )
    assert rejected.status_code == 422
    assert (
        client.post(
            "/api/legal-tasks",
            json={"document_id": doc, "deadline": receipt(), "due_at": "2026-10-01T00:00:00Z"},
        ).status_code
        == 422
    )
    response = client.post("/api/legal-tasks", json={"document_id": doc, "deadline": receipt()})
    assert response.status_code == 201, response.text
    task = response.json()
    assert task["due_at"] == "2026-10-28T23:59:59.999999+03:00"
    assert task["deadline_calculation"]["input"]["receipt_note"].startswith("Учебное")
    assert task["deadline_calculation"]["version"]
    assert store.get(doc)["result"] == before["result"]
    assert store.get(doc)["audit"][-1]["payload"]["deadline_calculation"] == task["deadline_calculation"]
    WorkService(store)  # Idempotent migration / process recreation keeps the exact saved version.
    assert client.get("/api/legal-tasks").json()[0] == task
    assert client.get("/api/legal-workspace").json()["items"][0]["task"] == task
    rows = list(
        csv.DictReader(
            io.StringIO(client.get("/api/legal-workspace/export").content.decode("utf-8-sig")), delimiter=";"
        )
    )
    assert rows[0]["Дата получения / исходного события"] == "2026-10-14"
    assert rows[0]["Версия расчёта"] == task["deadline_calculation"]["version"]
    assert "Ст. 128" in rows[0]["Правило расчёта"]
    assert (
        client.patch(
            f"/api/legal-tasks/{task['id']}",
            json={"revision": 0, "deadline": receipt(received_on="2026-10-15")},
        )
        .json()["due_at"]
        .startswith("2026-10-29")
    )
    stale = client.patch(f"/api/legal-tasks/{task['id']}", json={"revision": 0, "deadline": receipt()})
    assert stale.status_code == 409


def test_unrelated_updates_keep_snapshot_and_manual_override_clears_it_with_audit(deadline_app):
    client, store, doc = deadline_app
    task = client.post("/api/legal-tasks", json={"document_id": doc, "deadline": receipt()}).json()
    url = f"/api/legal-tasks/{task['id']}"
    same_instant = "2026-10-28T20:59:59.999999Z"
    unchanged = client.patch(url, json={"revision": 0, "due_at": same_instant, "title": "Контроль"}).json()
    assert unchanged["deadline_calculation"] == task["deadline_calculation"]
    invalid = client.patch(url, json={"revision": 1, "deadline": receipt(confirmed=False)})
    assert invalid.status_code == 422
    assert client.get("/api/legal-tasks").json()[0]["revision"] == 1
    manual = client.patch(url, json={"revision": 1, "deadline": None, "due_at": None}).json()
    assert manual["due_at"] is None and manual["deadline_calculation"] is None
    assert store.get(doc)["audit"][-1]["payload"]["changes"]["deadline_calculation"] is None
