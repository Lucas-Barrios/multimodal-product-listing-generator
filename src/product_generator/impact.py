"""Analysis for the baseline-versus-assisted impact study.

The question is not "does the model produce text" but "does the draft make the
work faster or better". That can only be answered by watching people do the
task, so this module computes nothing until real study records exist.

Every metric below returns ``not_measured`` on an empty or one-sided dataset,
and no function here synthesises a participant, a timing or an outcome.
"""

from __future__ import annotations

import statistics
from typing import Any

from .review_schema import StudyRecord

STUDY_VERSION = "v1"
CONDITIONS = ("baseline", "assisted")

#: Below this many participants per condition, differences are reported but
#: explicitly labelled as indicative rather than inferential.
MIN_PARTICIPANTS_FOR_INFERENCE = 12


def blank_study_record(participant_id: str, fixture_id: str, condition: str) -> dict[str, Any]:
    """An unfilled study record. Every measure is ``null`` until observed."""
    return {
        "study_version": STUDY_VERSION,
        "participant_id": participant_id,
        "fixture_id": fixture_id,
        "condition": condition,
        "started_at": None,
        "completed_at": None,
        "time_to_first_acceptable_seconds": None,
        "edit_count": None,
        "accepted": None,
        "quality_score": None,
        "api_cost_usd": None,
        "generation_failed": None,
        "retry_count": None,
        "notes": "",
    }


def _values(records: list[StudyRecord], field: str) -> list[float]:
    return [float(value) for record in records if (value := getattr(record, field)) is not None]


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 2) if values else None


def _condition_stats(records: list[StudyRecord]) -> dict[str, Any]:
    """Per-condition figures, each reporting its own sample size."""
    times = _values(records, "time_to_first_acceptable_seconds")
    edits = _values(records, "edit_count")
    quality = _values(records, "quality_score")
    accepted = [record.accepted for record in records if record.accepted is not None]
    costs = _values(records, "api_cost_usd")

    return {
        "tasks": len(records),
        "participants": len({record.participant_id for record in records}),
        "median_time_to_first_acceptable_seconds": _median(times),
        "time_sample_count": len(times),
        "average_edit_count": round(statistics.mean(edits), 2) if edits else None,
        "edit_sample_count": len(edits),
        "acceptance_rate": (
            round(sum(1 for value in accepted if value) / len(accepted), 4) if accepted else None
        ),
        "acceptance_sample_count": len(accepted),
        "mean_quality_score": round(statistics.mean(quality), 3) if quality else None,
        "quality_sample_count": len(quality),
        "total_api_cost_usd": round(sum(costs), 6) if costs else None,
    }


def analyse_study(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute impact metrics, or state plainly that nothing was measured.

    Formulas, computed only where both conditions have data:

    ``median_time_saving  = median(baseline_time) - median(assisted_time)``
    ``acceptance_rate     = accepted_tasks / tasks_with_an_acceptance_decision``
    ``average_edit_count  = mean(edit_count)``
    ``cost_per_accepted_listing = total_api_cost / accepted_assisted_listings``
    ``quality_score_difference  = mean(assisted_quality) - mean(baseline_quality)``
    """
    if not records:
        return _not_measured("No study records exist. No participant has run the task.")

    parsed = [StudyRecord.model_validate(record) for record in records]
    baseline = [record for record in parsed if record.condition == "baseline"]
    assisted = [record for record in parsed if record.condition == "assisted"]

    participants = {record.participant_id for record in parsed}

    if not baseline or not assisted:
        missing = "assisted" if not assisted else "baseline"
        return _not_measured(
            f"Records exist but the {missing} condition has none. A comparison "
            "needs both conditions.",
            participant_count=len(participants),
            task_count=len(parsed),
        )

    baseline_stats = _condition_stats(baseline)
    assisted_stats = _condition_stats(assisted)

    time_saving = _difference(
        baseline_stats["median_time_to_first_acceptable_seconds"],
        assisted_stats["median_time_to_first_acceptable_seconds"],
    )
    quality_difference = _difference(
        assisted_stats["mean_quality_score"], baseline_stats["mean_quality_score"]
    )

    accepted_assisted = sum(1 for record in assisted if record.accepted)
    assisted_cost = assisted_stats["total_api_cost_usd"]
    cost_per_accepted = (
        round(assisted_cost / accepted_assisted, 6)
        if assisted_cost is not None and accepted_assisted > 0
        else None
    )

    per_condition_participants = min(baseline_stats["participants"], assisted_stats["participants"])
    underpowered = per_condition_participants < MIN_PARTICIPANTS_FOR_INFERENCE

    return {
        "status": "measured",
        "study_version": STUDY_VERSION,
        "participant_count": len(participants),
        "task_count": len(parsed),
        "baseline": baseline_stats,
        "assisted": assisted_stats,
        "median_time_saving_seconds": time_saving,
        "quality_score_difference": quality_difference,
        "cost_per_accepted_listing_usd": cost_per_accepted,
        "accepted_assisted_listings": accepted_assisted,
        "generation_failures": sum(1 for record in assisted if record.generation_failed),
        "inference_supported": not underpowered,
        "limitations": [
            f"{len(participants)} participant(s) across {len(parsed)} task(s).",
            (
                "Sample is below the pre-registered threshold of "
                f"{MIN_PARTICIPANTS_FOR_INFERENCE} participants per condition, so "
                "differences are indicative and no significance test is reported."
                if underpowered
                else "Sample meets the pre-registered threshold; see docs/impact_study.md."
            ),
            "Time savings observed on synthetic fixtures need not transfer to a real catalogue.",
            "Revenue and conversion effects are NOT measured and must not be inferred from this.",
        ],
        "note": (
            "Observed pilot results only. Projected savings require the explicit "
            "assumptions documented in docs/impact_study.md."
        ),
    }


def _difference(first: float | None, second: float | None) -> float | None:
    if first is None or second is None:
        return None
    return round(first - second, 3)


def _not_measured(reason: str, **extra: Any) -> dict[str, Any]:
    return {
        "status": "not_measured",
        "study_version": STUDY_VERSION,
        "participant_count": extra.get("participant_count", 0),
        "task_count": extra.get("task_count", 0),
        "median_time_saving_seconds": None,
        "acceptance_rate": None,
        "average_edit_count": None,
        "cost_per_accepted_listing_usd": None,
        "quality_score_difference": None,
        "reason": reason,
        "note": (
            "User and business impact is not measured. It cannot be substituted "
            "with generated examples or projections."
        ),
    }


def project_time_saving(
    observed_saving_seconds: float | None,
    listings_per_month: int,
    assumptions: list[str],
) -> dict[str, Any]:
    """Project a monthly saving from an observed one, with assumptions attached.

    Refuses to project when nothing was observed: a projection built on no
    measurement is a guess wearing a number.
    """
    if observed_saving_seconds is None:
        return {
            "status": "not_measured",
            "projected_monthly_hours_saved": None,
            "reason": "no observed per-listing time saving to project from",
        }
    if listings_per_month <= 0:
        raise ValueError("listings_per_month must be greater than 0")

    hours = observed_saving_seconds * listings_per_month / 3600
    return {
        "status": "projected",
        "observed_saving_seconds_per_listing": observed_saving_seconds,
        "listings_per_month": listings_per_month,
        "projected_monthly_hours_saved": round(hours, 2),
        "assumptions": assumptions,
        "warning": (
            "PROJECTED, not measured. Valid only if the assumptions above hold and "
            "the pilot sample is representative of the real catalogue."
        ),
    }
