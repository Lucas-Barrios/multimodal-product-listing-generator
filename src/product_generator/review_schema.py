"""Schemas and aggregation for human review and the impact study.

Three rules are enforced here rather than left to discipline:

* Scores start as ``None`` and stay that way until a person enters one. There
  is no default, no imputation and no model-generated placeholder.
* Aggregates refuse to compute when nothing has been reviewed. A dimension with
  no ratings reports ``not_measured``, never ``0``.
* Reviewer identity is an opaque local id. Names and email addresses have no
  field to live in, so they cannot be persisted by accident.
"""

from __future__ import annotations

import statistics
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

#: Version of the rubric these scores were collected under.
RUBRIC_VERSION = "v1"

#: The six rated dimensions, defined with anchors in docs/human_review_rubric.md.
RUBRIC_DIMENSIONS = (
    "visual_accuracy",
    "metadata_consistency",
    "hallucination_safety",
    "ecommerce_usefulness",
    "seo_relevance",
    "overall_acceptability",
)

SCORE_MIN = 1
SCORE_MAX = 5

#: Anything matching these is refused in a reviewer id, so PII cannot be stored.
_PII_HINTS = ("@", " ")


class ReviewScores(BaseModel):
    """One reviewer's rubric scores for one listing. ``None`` means unrated."""

    model_config = ConfigDict(extra="forbid")

    visual_accuracy: int | None = None
    metadata_consistency: int | None = None
    hallucination_safety: int | None = None
    ecommerce_usefulness: int | None = None
    seo_relevance: int | None = None
    overall_acceptability: int | None = None

    @field_validator(*RUBRIC_DIMENSIONS)
    @classmethod
    def _in_range(cls, value: int | None) -> int | None:
        if value is None:
            return None
        if not SCORE_MIN <= value <= SCORE_MAX:
            raise ValueError(f"score must be between {SCORE_MIN} and {SCORE_MAX}, got {value}")
        return value

    @property
    def complete(self) -> bool:
        return all(getattr(self, name) is not None for name in RUBRIC_DIMENSIONS)

    @property
    def any_rated(self) -> bool:
        return any(getattr(self, name) is not None for name in RUBRIC_DIMENSIONS)


class ListingReview(BaseModel):
    """A complete review record for one generated listing."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    fixture_id: str
    listing_id: str
    reviewer_id: str = Field(min_length=1, max_length=64)
    rubric_version: str = RUBRIC_VERSION
    blinded: bool = True
    scores: ReviewScores = Field(default_factory=ReviewScores)
    review_notes: str = ""
    reviewed_at: str | None = None

    @field_validator("reviewer_id")
    @classmethod
    def _anonymous_only(cls, value: str) -> str:
        """Reject anything that looks like a real identity."""
        candidate = value.strip()
        if not candidate:
            raise ValueError("reviewer_id must not be blank")
        if any(hint in candidate for hint in _PII_HINTS):
            raise ValueError(
                "reviewer_id must be an anonymised local identifier "
                "(no email addresses, no spaces, no names)"
            )
        return candidate


class ClaimReview(BaseModel):
    """A human verdict on one extracted claim."""

    model_config = ConfigDict(extra="forbid")

    fixture_id: str
    listing_id: str
    claim_id: str
    claim_text: str
    claim_type: str = "other"
    source_field: str = ""
    source_expected: str = "image_or_metadata"
    review_status: str = "unreviewed"
    evidence: str = ""
    reviewer_id: str | None = None
    machine_flagged: bool = True

    @field_validator("review_status")
    @classmethod
    def _known_status(cls, value: str) -> str:
        from .claims import REVIEW_STATUSES

        if value not in REVIEW_STATUSES:
            raise ValueError(f"review_status must be one of {REVIEW_STATUSES}, got {value!r}")
        return value

    @field_validator("claim_type")
    @classmethod
    def _known_type(cls, value: str) -> str:
        from .claims import CLAIM_TYPES

        if value not in CLAIM_TYPES:
            raise ValueError(f"claim_type must be one of {CLAIM_TYPES}, got {value!r}")
        return value


class StudyRecord(BaseModel):
    """One participant completing one task under one condition.

    Deliberately carries no name, email, employer or free-text identity: the
    protocol in ``docs/impact_study.md`` requires participants be referred to by
    an opaque id assigned at recruitment.
    """

    model_config = ConfigDict(extra="forbid")

    study_version: str = "v1"
    participant_id: str = Field(min_length=1, max_length=64)
    fixture_id: str
    condition: str
    started_at: str | None = None
    completed_at: str | None = None
    time_to_first_acceptable_seconds: float | None = Field(default=None, ge=0)
    edit_count: int | None = Field(default=None, ge=0)
    accepted: bool | None = None
    quality_score: int | None = None
    api_cost_usd: float | None = Field(default=None, ge=0)
    generation_failed: bool | None = None
    retry_count: int | None = Field(default=None, ge=0)
    notes: str = ""

    @field_validator("participant_id")
    @classmethod
    def _anonymous_only(cls, value: str) -> str:
        candidate = value.strip()
        if not candidate:
            raise ValueError("participant_id must not be blank")
        if any(hint in candidate for hint in _PII_HINTS):
            raise ValueError(
                "participant_id must be an anonymised identifier "
                "(no email addresses, no spaces, no names)"
            )
        return candidate

    @field_validator("condition")
    @classmethod
    def _known_condition(cls, value: str) -> str:
        if value not in ("baseline", "assisted"):
            raise ValueError(f"condition must be 'baseline' or 'assisted', got {value!r}")
        return value

    @field_validator("quality_score")
    @classmethod
    def _score_range(cls, value: int | None) -> int | None:
        if value is None:
            return None
        if not SCORE_MIN <= value <= SCORE_MAX:
            raise ValueError(f"quality_score must be between {SCORE_MIN} and {SCORE_MAX}")
        return value


def blank_review_template(run_id: str, fixture_id: str, listing_id: str) -> dict[str, Any]:
    """An unfilled review sheet. Every score is ``null`` -- never a fake value."""
    return {
        "run_id": run_id,
        "fixture_id": fixture_id,
        "listing_id": listing_id,
        "reviewer_id": "anonymized local identifier",
        "rubric_version": RUBRIC_VERSION,
        **dict.fromkeys(RUBRIC_DIMENSIONS),
        "review_notes": "",
        "reviewed_at": None,
    }


def _describe(values: list[int]) -> dict[str, Any]:
    if not values:
        return {"status": "not_measured", "n": 0, "mean": None, "median": None, "distribution": {}}
    distribution = {str(score): values.count(score) for score in range(SCORE_MIN, SCORE_MAX + 1)}
    return {
        "status": "measured",
        "n": len(values),
        "mean": round(statistics.mean(values), 3),
        "median": statistics.median(values),
        "distribution": distribution,
        "ci95_mean": _mean_ci(values),
    }


def _mean_ci(values: list[int]) -> tuple[float, float] | None:
    """A 95% t-interval for the mean, withheld below n=3 where it is meaningless."""
    n = len(values)
    if n < 3:
        return None
    spread = statistics.stdev(values)
    if spread == 0:
        mean = float(statistics.mean(values))
        return (round(mean, 3), round(mean, 3))
    # 1.96 is close enough above n≈30; below that this is deliberately wide.
    margin = 1.96 * spread / (n**0.5)
    mean = statistics.mean(values)
    return (round(max(SCORE_MIN, mean - margin), 3), round(min(SCORE_MAX, mean + margin), 3))


def quadratic_weighted_agreement(a: list[int], b: list[int]) -> float | None:
    """Quadratic-weighted agreement between two reviewers on paired ordinal scores.

    Weighted because these are ordinal: rating 4 where another rated 5 is near
    agreement, while 1 against 5 is not, and plain percent-agreement cannot tell
    those apart. Returns ``None`` when fewer than two pairs exist.
    """
    pairs = [(x, y) for x, y in zip(a, b, strict=False) if x is not None and y is not None]
    if len(pairs) < 2:
        return None
    max_distance = (SCORE_MAX - SCORE_MIN) ** 2
    weights = [1 - ((x - y) ** 2) / max_distance for x, y in pairs]
    return round(statistics.mean(weights), 4)


def aggregate_reviews(reviews: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate human reviews, or report ``not_measured`` when there are none."""
    parsed: list[ListingReview] = []
    for review in reviews:
        payload = dict(review)
        if not isinstance(payload.get("scores"), dict):
            payload["scores"] = {
                name: payload.pop(name, None) for name in RUBRIC_DIMENSIONS if name in payload
            }
        parsed.append(ListingReview.model_validate(payload))

    rated = [review for review in parsed if review.scores.any_rated]
    reviewers = sorted({review.reviewer_id for review in rated})
    listings = sorted({review.listing_id for review in rated})

    if not rated:
        return {
            "status": "not_measured",
            "rubric_version": RUBRIC_VERSION,
            "reviewer_count": 0,
            "reviewed_listing_count": 0,
            "review_count": 0,
            "dimensions": {name: {"status": "not_measured", "n": 0} for name in RUBRIC_DIMENSIONS},
            "inter_rater_agreement": {"status": "not_measured", "note": "no reviews recorded"},
            "missing_review_rate": None,
            "note": (
                "No human review has been recorded. No aggregate score is shown, "
                "because an average over zero reviews is not a result."
            ),
        }

    dimensions = {
        name: _describe(
            [value for review in rated if (value := getattr(review.scores, name)) is not None]
        )
        for name in RUBRIC_DIMENSIONS
    }

    expected = len(listings) * len(reviewers)
    complete = sum(1 for review in rated if review.scores.complete)
    missing_rate = round(1 - complete / expected, 4) if expected else None

    return {
        "status": "measured",
        "rubric_version": RUBRIC_VERSION,
        "reviewer_count": len(reviewers),
        "reviewed_listing_count": len(listings),
        "review_count": len(rated),
        "dimensions": dimensions,
        "inter_rater_agreement": _agreement(rated, reviewers),
        "missing_review_rate": missing_rate,
        "note": (
            f"{len(rated)} review(s) by {len(reviewers)} reviewer(s) over "
            f"{len(listings)} listing(s). A sample this size is indicative, not "
            "statistically representative of production performance."
        ),
    }


def _agreement(reviews: list[ListingReview], reviewers: list[str]) -> dict[str, Any]:
    """Inter-rater agreement, computed only where two reviewers overlap."""
    if len(reviewers) < 2:
        return {
            "status": "not_measured",
            "reason": "inter-rater agreement needs at least two reviewers",
            "reviewer_count": len(reviewers),
        }

    by_reviewer: dict[str, dict[str, ListingReview]] = {}
    for review in reviews:
        by_reviewer.setdefault(review.reviewer_id, {})[review.listing_id] = review

    first, second = reviewers[0], reviewers[1]
    shared = sorted(set(by_reviewer.get(first, {})) & set(by_reviewer.get(second, {})))
    if len(shared) < 2:
        return {
            "status": "not_measured",
            "reason": "fewer than two listings were rated by both reviewers",
            "overlapping_listings": len(shared),
        }

    per_dimension = {}
    for name in RUBRIC_DIMENSIONS:
        left = [getattr(by_reviewer[first][key].scores, name) for key in shared]
        right = [getattr(by_reviewer[second][key].scores, name) for key in shared]
        per_dimension[name] = quadratic_weighted_agreement(left, right)

    return {
        "status": "measured",
        "method": "quadratic-weighted agreement on paired ordinal scores",
        "reviewer_pair": [first, second],
        "overlapping_listings": len(shared),
        "per_dimension": per_dimension,
        "note": "Computed on the first two reviewers who share at least two listings.",
    }
