"""Pricing configuration and cost estimation.

The behaviour under test is a policy: an unknown price yields ``unavailable``,
never a guess.
"""

from __future__ import annotations

import json

import pytest

from product_generator.pricing import (
    ModelPricing,
    PricingError,
    load_pricing,
    worst_case_cost_usd,
)


def _write(tmp_path, payload):
    path = tmp_path / "pricing.json"
    path.write_text(json.dumps(payload))
    return path


def test_shipped_config_does_not_invent_prices():
    """The repository must not claim prices nobody verified."""
    pricing = load_pricing("gpt-4o")
    assert not pricing.available
    assert pricing.cost_usd({"prompt_tokens": 1000, "completion_tokens": 500}) is None


def test_cost_uses_the_documented_formula(tmp_path):
    path = _write(
        tmp_path,
        {
            "models": {
                "m": {
                    "input_usd_per_1m_tokens": 2.5,
                    "output_usd_per_1m_tokens": 10.0,
                    "effective_date": "2026-01-01",
                    "source": "test",
                }
            }
        },
    )
    pricing = load_pricing("m", path=path)
    # 1000/1e6*2.5 + 500/1e6*10 = 0.0025 + 0.005
    assert pricing.cost_usd({"prompt_tokens": 1000, "completion_tokens": 500}) == 0.0075


def test_missing_usage_fields_yield_no_cost():
    pricing = ModelPricing("m", 2.5, 10.0, "2026-01-01", "test")
    assert pricing.cost_usd(None) is None
    assert pricing.cost_usd({}) is None
    assert pricing.cost_usd({"prompt_tokens": 100}) is None
    assert pricing.cost_usd({"completion_tokens": 100}) is None


def test_unknown_model_is_unavailable_not_zero():
    pricing = load_pricing("not-a-model")
    assert not pricing.available
    assert "unavailable" in pricing.source


def test_absent_config_file_is_unavailable(tmp_path):
    pricing = load_pricing("m", path=tmp_path / "nope.json")
    assert not pricing.available


def test_malformed_config_raises(tmp_path):
    path = tmp_path / "pricing.json"
    path.write_text("{oops")
    with pytest.raises(PricingError, match="not valid JSON"):
        load_pricing("m", path=path)


def test_non_object_config_raises(tmp_path):
    path = _write(tmp_path, ["not", "an", "object"])
    with pytest.raises(PricingError, match="must contain a JSON object"):
        load_pricing("m", path=path)


def test_negative_rate_rejected(tmp_path):
    path = _write(
        tmp_path,
        {"models": {"m": {"input_usd_per_1m_tokens": -1, "effective_date": "2026-01-01"}}},
    )
    with pytest.raises(PricingError, match="must not be negative"):
        load_pricing("m", path=path)


def test_non_numeric_rate_rejected(tmp_path):
    path = _write(tmp_path, {"models": {"m": {"input_usd_per_1m_tokens": "cheap"}}})
    with pytest.raises(PricingError, match="must be a number or null"):
        load_pricing("m", path=path)


def test_price_without_effective_date_rejected(tmp_path):
    """An undated price cannot be cited, so it is not accepted."""
    path = _write(
        tmp_path,
        {"models": {"m": {"input_usd_per_1m_tokens": 2.5, "output_usd_per_1m_tokens": 10.0}}},
    )
    with pytest.raises(PricingError, match="effective_date"):
        load_pricing("m", path=path)


def test_partial_pricing_is_not_available(tmp_path):
    path = _write(
        tmp_path,
        {"models": {"m": {"input_usd_per_1m_tokens": 2.5, "effective_date": "2026-01-01"}}},
    )
    assert not load_pricing("m", path=path).available


def test_worst_case_is_pessimistic_and_scales():
    pricing = ModelPricing("m", 2.5, 10.0, "2026-01-01", "test")
    one = worst_case_cost_usd(pricing, 1, 1000, 3000)
    ten = worst_case_cost_usd(pricing, 10, 1000, 3000)
    assert one == 0.0175
    assert ten == round(one * 10, 8)


def test_worst_case_unavailable_without_pricing():
    assert worst_case_cost_usd(ModelPricing("m", None, None, None, "x"), 10, 1000, 3000) is None


def test_to_dict_reports_availability():
    assert load_pricing("gpt-4o").to_dict()["cost_estimation_available"] is False


def test_non_object_models_section_raises(tmp_path):
    path = _write(tmp_path, {"models": ["not", "an", "object"]})
    with pytest.raises(PricingError, match="'models' must be an object"):
        load_pricing("m", path=path)


def test_non_object_model_entry_raises(tmp_path):
    path = _write(tmp_path, {"models": {"m": "cheap"}})
    with pytest.raises(PricingError, match="must be an object"):
        load_pricing("m", path=path)


def test_worst_case_is_none_when_a_rate_is_missing():
    """A half-configured price cannot bound a run."""
    assert worst_case_cost_usd(ModelPricing("m", 2.5, None, "2026-01-01", "x"), 5, 100, 100) is None


def test_boolean_is_not_accepted_as_a_rate(tmp_path):
    path = _write(tmp_path, {"models": {"m": {"input_usd_per_1m_tokens": True}}})
    with pytest.raises(PricingError, match="must be a number or null"):
        load_pricing("m", path=path)
