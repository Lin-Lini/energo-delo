import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

MODULE = Path(__file__).parents[2] / "scripts/research_api.py"
spec = importlib.util.spec_from_file_location("research_api", MODULE)
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)


@pytest.mark.parametrize("values", [(float("nan"), 1, 1), (1, float("inf"), 1), (1, 1, -1), (0, 1, 1)])
def test_invalid_budget_cannot_disable_limit(values):
    with pytest.raises(ValueError):
        api.ReservationBudget(*values, 1000)


def test_budget_reserves_full_output_and_declines_before_request(monkeypatch):
    monkeypatch.setattr(
        api,
        "build_extraction_prompt",
        lambda *args: SimpleNamespace(messages=[{"role": "user", "content": "Русский текст"}]),
    )
    budget = api.ReservationBudget(0.7, 100, 100, 1000)
    budget.prompt([], [], {})
    assert 0.5 < budget.reserved < 0.7
    reserved = budget.reserved
    with pytest.raises(ValueError, match="not sent"):
        budget.prompt([], [], {})
    assert budget.reserved == reserved
    assert len(budget.reservations) == 1


def test_large_baseline_is_rejected_before_config_or_network(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "load_run", lambda path: ({}, {}, [{"file": str(i)} for i in range(4)]))
    with pytest.raises(ValueError, match="document cap"):
        api.replay_api(
            tmp_path,
            tmp_path / "out",
            tmp_path / "no-secret",
            "test",
            allow_api=True,
            budget_rub=20,
            input_price=10,
            output_price=20,
            price_date="2026-10-13",
        )
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("usage", [{}, {"prompt_tokens": 10, "completion_tokens": 5073}])
def test_unknown_usage_or_reasoning_overrun_stops_further_requests(usage):
    budget = api.ReservationBudget(20, 38.95, 326.32, 4096)
    assert budget.observe(usage)
    with pytest.raises(ValueError, match="further requests"):
        budget.prompt([], [], {})
    assert not budget.reservations
