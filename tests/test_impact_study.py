"""Impact-study analysis. Its most important behaviour is refusing to compute."""

from __future__ import annotations

import pytest

from product_generator.impact import (
    MIN_PARTICIPANTS_FOR_INFERENCE,
    analyse_study,
    blank_study_record,
    project_time_saving,
)


def _record(participant, condition, **fields):
    return {**blank_study_record(participant, "f1", condition), **fields}


def test_blank_record_contains_no_measurements():
    record = blank_study_record("p001", "f1", "baseline")
    for field in (
        "time_to_first_acceptable_seconds",
        "edit_count",
        "accepted",
        "quality_score",
        "api_cost_usd",
        "started_at",
        "completed_at",
    ):
        assert record[field] is None


def test_blank_record_carries_no_personal_fields():
    record = blank_study_record("p001", "f1", "baseline")
    for forbidden in ("name", "email", "employer", "age"):
        assert forbidden not in record


def test_no_records_is_not_measured():
    result = analyse_study([])
    assert result["status"] == "not_measured"
    assert result["participant_count"] == 0
    assert result["median_time_saving_seconds"] is None
    assert result["acceptance_rate"] is None


def test_one_sided_data_cannot_be_compared():
    result = analyse_study([_record("p001", "baseline", time_to_first_acceptable_seconds=300)])
    assert result["status"] == "not_measured"
    assert "assisted" in result["reason"]


def test_missing_baseline_is_also_not_measured():
    result = analyse_study([_record("p001", "assisted", time_to_first_acceptable_seconds=100)])
    assert result["status"] == "not_measured"
    assert "baseline" in result["reason"]


def test_time_saving_uses_the_documented_formula():
    records = [
        _record("p001", "baseline", time_to_first_acceptable_seconds=300),
        _record("p002", "baseline", time_to_first_acceptable_seconds=400),
        _record("p001", "assisted", time_to_first_acceptable_seconds=120),
        _record("p002", "assisted", time_to_first_acceptable_seconds=180),
    ]
    result = analyse_study(records)
    assert result["status"] == "measured"
    assert result["median_time_saving_seconds"] == 200.0  # median 350 - median 150


def test_cost_per_accepted_listing():
    records = [
        _record("p001", "baseline", accepted=True),
        _record("p001", "assisted", accepted=True, api_cost_usd=0.02),
        _record("p002", "assisted", accepted=False, api_cost_usd=0.02),
    ]
    result = analyse_study(records)
    assert result["accepted_assisted_listings"] == 1
    assert result["cost_per_accepted_listing_usd"] == 0.04


def test_no_accepted_listing_means_no_cost_per_listing():
    records = [
        _record("p001", "baseline", accepted=False),
        _record("p001", "assisted", accepted=False, api_cost_usd=0.02),
    ]
    assert analyse_study(records)["cost_per_accepted_listing_usd"] is None


def test_partial_measures_report_their_own_sample_size():
    records = [
        _record("p001", "baseline", time_to_first_acceptable_seconds=300),
        _record("p001", "assisted", edit_count=3),
    ]
    result = analyse_study(records)
    assert result["baseline"]["time_sample_count"] == 1
    assert result["assisted"]["time_sample_count"] == 0
    assert result["median_time_saving_seconds"] is None
    assert result["assisted"]["average_edit_count"] == 3


def test_small_samples_do_not_support_inference():
    records = [
        _record("p001", "baseline", time_to_first_acceptable_seconds=300),
        _record("p001", "assisted", time_to_first_acceptable_seconds=100),
    ]
    result = analyse_study(records)
    assert result["inference_supported"] is False
    assert any(str(MIN_PARTICIPANTS_FOR_INFERENCE) in item for item in result["limitations"])


def test_revenue_effects_are_explicitly_disclaimed():
    records = [_record("p001", "baseline"), _record("p001", "assisted")]
    limitations = " ".join(analyse_study(records)["limitations"]).lower()
    assert "revenue" in limitations and "not measured" in limitations


def test_quality_difference_is_assisted_minus_baseline():
    records = [
        _record("p001", "baseline", quality_score=3),
        _record("p001", "assisted", quality_score=4),
    ]
    assert analyse_study(records)["quality_score_difference"] == 1.0


def test_acceptance_rate_ignores_undecided_tasks():
    records = [
        _record("p001", "baseline", accepted=None),
        _record("p001", "assisted", accepted=True),
        _record("p002", "assisted", accepted=False),
    ]
    result = analyse_study(records)
    assert result["assisted"]["acceptance_rate"] == 0.5
    assert result["baseline"]["acceptance_rate"] is None


def test_projection_refuses_without_an_observation():
    assert project_time_saving(None, 1000, [])["status"] == "not_measured"


def test_projection_is_labelled_as_a_projection():
    result = project_time_saving(180, 1000, ["assumes parity with the pilot"])
    assert result["status"] == "projected"
    assert result["projected_monthly_hours_saved"] == 50.0
    assert "PROJECTED, not measured" in result["warning"]
    assert result["assumptions"]


def test_projection_rejects_a_nonsense_volume():
    with pytest.raises(ValueError):
        project_time_saving(180, 0, [])
