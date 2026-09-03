"""Telemetry: usage capture, latency reporting and budget enforcement."""

from __future__ import annotations

import pytest

from product_generator.pricing import ModelPricing
from product_generator.telemetry import (
    FORBIDDEN_KEYS,
    BudgetTracker,
    CallTelemetry,
    extract_response_id,
    summarize_latency,
    utc_now_iso,
)

PRICED = ModelPricing("m", 2.5, 10.0, "2026-01-01", "test")
UNPRICED = ModelPricing("m", None, None, None, "unavailable")


def test_usage_and_cost_are_captured():
    telemetry = CallTelemetry(fixture_id="f", model="m")
    telemetry.record_usage({"prompt_tokens": 1000, "completion_tokens": 500}, PRICED)
    assert telemetry.total_tokens is None  # not supplied by the response
    assert telemetry.prompt_tokens == 1000
    assert telemetry.usage_available is True
    assert telemetry.cost_status == "estimated"
    assert telemetry.estimated_cost_usd == 0.0075


def test_missing_usage_is_reported_not_guessed():
    telemetry = CallTelemetry(fixture_id="f", model="m")
    telemetry.record_usage(None, PRICED)
    assert telemetry.usage_available is False
    assert telemetry.cost_status == "unavailable_no_usage"
    assert telemetry.estimated_cost_usd is None


def test_usage_without_pricing_keeps_tokens_but_no_cost():
    """The two reasons cost is missing must stay distinguishable."""
    telemetry = CallTelemetry(fixture_id="f", model="m")
    telemetry.record_usage({"prompt_tokens": 10, "completion_tokens": 5}, UNPRICED)
    assert telemetry.usage_available is True
    assert telemetry.prompt_tokens == 10
    assert telemetry.cost_status == "unavailable_no_pricing"
    assert telemetry.estimated_cost_usd is None


def test_telemetry_dict_carries_no_sensitive_keys():
    data = CallTelemetry(fixture_id="f", model="m").to_dict()
    assert not FORBIDDEN_KEYS & set(data)


def test_response_id_extraction():
    assert extract_response_id({"id": "chatcmpl-abc"}) == "chatcmpl-abc"
    assert extract_response_id(None) is None
    assert extract_response_id({}) is None

    class Response:
        id = "chatcmpl-xyz"

    assert extract_response_id(Response()) == "chatcmpl-xyz"


def test_latency_summary_reports_the_distribution():
    summary = summarize_latency([100.0, 200.0, 300.0, 400.0])
    assert summary["sample_count"] == 4
    assert summary["median_ms"] == 250.0
    assert summary["min_ms"] == 100.0
    assert summary["max_ms"] == 400.0


def test_p95_is_withheld_on_a_small_sample():
    """A p95 from three points is noise; it must not be presented as a statistic."""
    summary = summarize_latency([100.0, 200.0, 300.0])
    assert summary["p95_ms"] is None
    assert summary["p95_status"] == "sample_too_small"


def test_p95_is_reported_once_the_sample_supports_it():
    summary = summarize_latency([float(value) for value in range(1, 41)])
    assert summary["p95_status"] == "measured"
    assert summary["p95_ms"] is not None


def test_empty_latency_is_not_measured():
    summary = summarize_latency([])
    assert summary["sample_count"] == 0
    assert summary["median_ms"] is None
    assert summary["p95_status"] == "not_measured"


def test_budget_rejects_a_non_positive_ceiling():
    with pytest.raises(ValueError):
        BudgetTracker(max_cost_usd=0)


def test_budget_tracks_spending():
    budget = BudgetTracker(max_cost_usd=1.0)
    telemetry = CallTelemetry(fixture_id="f", model="m", estimated_cost_usd=0.25)
    budget.charge(telemetry)
    assert budget.spent_usd == 0.25
    assert budget.remaining_usd == 0.75
    assert budget.calls_charged == 1


def test_budget_counts_unmeasured_calls_separately():
    budget = BudgetTracker(max_cost_usd=1.0)
    budget.charge(CallTelemetry(fixture_id="f", model="m"))
    assert budget.unmeasured_calls == 1
    assert budget.spent_usd == 0.0
    assert budget.to_dict()["cost_status"] == "unavailable"


def test_budget_refuses_a_call_that_would_exceed_the_ceiling():
    budget = BudgetTracker(max_cost_usd=1.0)
    budget.charge(CallTelemetry(fixture_id="f", model="m", estimated_cost_usd=0.9))
    assert budget.can_afford(0.05) is True
    assert budget.can_afford(0.5) is False


def test_a_stopped_budget_affords_nothing():
    budget = BudgetTracker(max_cost_usd=1.0)
    budget.stop("manual halt")
    assert budget.can_afford(0.0001) is False
    assert budget.to_dict()["stopped_reason"] == "manual halt"


def test_unknown_next_cost_is_allowed_here_and_stopped_by_the_runner():
    """can_afford cannot judge an unknown cost; the run-level rule handles it."""
    assert BudgetTracker(max_cost_usd=1.0).can_afford(None) is True


def test_timestamps_are_iso_utc():
    assert utc_now_iso().endswith("+00:00")
