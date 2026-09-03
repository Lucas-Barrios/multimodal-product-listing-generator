"""Deterministic quality scoring for generated listings.

Every value in a quality report is computed in Python. The language model is
never asked to grade its own output.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from .models import (
    DESCRIPTION_MAX_WORDS,
    DESCRIPTION_MIN_WORDS,
    FEATURES_MAX,
    FEATURES_MIN,
    KEYWORDS_MAX,
    KEYWORDS_MIN,
    TITLE_MAX_CHARS,
    ProductListing,
    count_words,
    split_keywords,
)


def quality_report(listing: Any) -> dict[str, Any]:
    """Produce a deterministic quality report for a listing.

    Accepts either a validated :class:`ProductListing` or a raw dict, so a
    response that failed validation can still be inspected and reported on.
    """
    if isinstance(listing, ProductListing):
        payload: dict[str, Any] = listing.model_dump()
        schema_valid = True
        schema_error: str | None = None
    else:
        payload = dict(listing) if isinstance(listing, dict) else {}
        try:
            ProductListing.model_validate(payload)
            schema_valid = True
            schema_error = None
        except ValidationError as error:
            schema_valid = False
            schema_error = error.errors()[0]["msg"] if error.errors() else str(error)

    title = str(payload.get("title", "") or "").strip()
    description = str(payload.get("description", "") or "").strip()
    features = payload.get("features") or []
    features = [str(item).strip() for item in features if str(item).strip()]
    keywords = split_keywords(payload.get("keywords") or "")

    description_word_count = count_words(description)
    feature_count = len(features)
    keyword_count = len(keywords)

    checks = {
        "title_non_empty": bool(title),
        "title_under_60_chars": bool(title) and len(title) <= TITLE_MAX_CHARS,
        "description_word_count_in_range": (
            DESCRIPTION_MIN_WORDS <= description_word_count <= DESCRIPTION_MAX_WORDS
        ),
        "feature_count_in_range": FEATURES_MIN <= feature_count <= FEATURES_MAX,
        "keyword_count_in_range": KEYWORDS_MIN <= keyword_count <= KEYWORDS_MAX,
    }

    report: dict[str, Any] = {
        "schema_valid": schema_valid,
        "title_length": len(title),
        "title_under_60_chars": checks["title_under_60_chars"],
        "description_word_count": description_word_count,
        "feature_count": feature_count,
        "keyword_count": keyword_count,
        "checks": checks,
        "quality_checks_passed": schema_valid and all(checks.values()),
    }
    if schema_error is not None:
        report["schema_error"] = schema_error
    return report


def aggregate_quality(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per-listing reports into deterministic summary statistics."""
    total = len(reports)
    if total == 0:
        return {
            "listings": 0,
            "passed": 0,
            "pass_rate": None,
            "mean_description_word_count": None,
            "mean_feature_count": None,
            "mean_keyword_count": None,
        }

    passed = sum(1 for report in reports if report["quality_checks_passed"])

    def mean(field: str) -> float:
        return round(sum(report[field] for report in reports) / total, 2)

    return {
        "listings": total,
        "passed": passed,
        "pass_rate": round(passed / total, 4),
        "mean_description_word_count": mean("description_word_count"),
        "mean_feature_count": mean("feature_count"),
        "mean_keyword_count": mean("keyword_count"),
    }
