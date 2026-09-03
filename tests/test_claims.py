"""Claim extraction and hallucination-rate aggregation.

The aggregation edge cases matter most: a metric that quietly returns 0 when
nothing was reviewed would be a fabricated result.
"""

from __future__ import annotations

from product_generator.claims import (
    aggregate_claims,
    classify_claim,
    empty_field_count,
    extract_claim_candidates,
    metadata_consistency,
    wilson_interval,
)

LISTING = {
    "title": "Navy Cotton Shirt",
    "description": "Made from 100% cotton. It is waterproof to 50 metres. A navy shirt.",
    "features": ["Hand-stitched seams", "Certified organic fabric", "Comfortable"],
    "keywords": "navy, shirt",
}


def test_candidates_are_flagged_but_never_judged():
    candidates = extract_claim_candidates(LISTING, "f1", "l1")
    assert candidates
    for candidate in candidates:
        assert candidate["review_status"] == "unreviewed"
        assert candidate["machine_flagged"] is True
        assert candidate["reviewer_id"] is None


def test_candidate_types_are_recognised():
    types = {c["claim_type"] for c in extract_claim_candidates(LISTING, "f1", "l1")}
    assert {"material", "performance", "construction", "certification"} & types


def test_unremarkable_text_is_not_flagged():
    assert classify_claim("It is a nice product for everyday wear.") is None


def test_duplicate_claims_are_collapsed():
    listing = {
        "description": "Made from 100% cotton. Made from 100% cotton.",
        "features": ["Made from 100% cotton"],
        "title": "",
    }
    texts = [c["claim_text"] for c in extract_claim_candidates(listing, "f", "l")]
    assert len(texts) == len(set(texts))


def test_empty_listing_produces_no_candidates():
    assert extract_claim_candidates({}, "f", "l") == []


# -- aggregation edge cases ---------------------------------------------


def test_no_claims_is_not_measured():
    result = aggregate_claims([])
    assert result["status"] == "not_measured"
    assert result["claim_hallucination_rate"] is None
    assert result["listing_hallucination_rate"] is None


def test_unreviewed_claims_yield_no_rate():
    """Extracted-but-unreviewed candidates must never become a hallucination rate."""
    result = aggregate_claims(extract_claim_candidates(LISTING, "f1", "l1"))
    assert result["status"] == "not_measured"
    assert result["claim_hallucination_rate"] is None
    assert result["unreviewed_claims"] > 0


def test_all_not_verifiable_yields_no_rate():
    claims = [
        {"listing_id": "l1", "claim_type": "material", "review_status": "not_verifiable"},
        {"listing_id": "l1", "claim_type": "brand", "review_status": "not_verifiable"},
    ]
    result = aggregate_claims(claims)
    assert result["claim_hallucination_rate"] is None
    assert result["not_verifiable_claims"] == 2
    assert "denominator is zero" in result["note"]


def test_not_verifiable_is_excluded_from_the_denominator():
    claims = [
        {"listing_id": "l1", "claim_type": "material", "review_status": "unsupported"},
        {"listing_id": "l1", "claim_type": "care", "review_status": "supported"},
        {"listing_id": "l1", "claim_type": "brand", "review_status": "not_verifiable"},
    ]
    result = aggregate_claims(claims)
    assert result["reviewed_verifiable_claims"] == 2
    assert result["claim_hallucination_rate"] == 0.5


def test_irrelevant_claims_are_excluded_too():
    claims = [
        {"listing_id": "l1", "claim_type": "material", "review_status": "unsupported"},
        {"listing_id": "l1", "claim_type": "other", "review_status": "irrelevant"},
    ]
    result = aggregate_claims(claims)
    assert result["reviewed_verifiable_claims"] == 1
    assert result["irrelevant_claims"] == 1


def test_listing_rate_counts_listings_not_claims():
    claims = [
        {"listing_id": "l1", "claim_type": "material", "review_status": "unsupported"},
        {"listing_id": "l1", "claim_type": "brand", "review_status": "unsupported"},
        {"listing_id": "l2", "claim_type": "care", "review_status": "supported"},
    ]
    result = aggregate_claims(claims)
    assert result["listing_hallucination_rate"] == 0.5
    assert result["claim_hallucination_rate"] == round(2 / 3, 4)


def test_partial_review_only_counts_reviewed_claims():
    claims = [
        {"listing_id": "l1", "claim_type": "material", "review_status": "unsupported"},
        {"listing_id": "l1", "claim_type": "care", "review_status": "unreviewed"},
    ]
    result = aggregate_claims(claims)
    assert result["reviewed_claims"] == 1
    assert result["unreviewed_claims"] == 1
    assert result["claim_hallucination_rate"] == 1.0


def test_worst_categories_are_reported():
    claims = [
        {"listing_id": "l1", "claim_type": "material", "review_status": "unsupported"},
        {"listing_id": "l2", "claim_type": "material", "review_status": "unsupported"},
        {"listing_id": "l3", "claim_type": "brand", "review_status": "unsupported"},
    ]
    by_type = aggregate_claims(claims)["unsupported_by_claim_type"]
    assert list(by_type)[0] == "material"
    assert by_type["material"] == 2


def test_confidence_interval_method_is_documented():
    result = aggregate_claims(
        [{"listing_id": "l1", "claim_type": "care", "review_status": "supported"}]
    )
    assert "Wilson" in result["confidence_interval_method"]
    assert result["claim_hallucination_ci95"] is not None


def test_wilson_interval_bounds():
    assert wilson_interval(0, 0) is None
    low, high = wilson_interval(0, 10)
    assert low == 0.0 and 0 < high < 1
    low, high = wilson_interval(5, 10)
    assert low < 0.5 < high


# -- deterministic quality helpers --------------------------------------


def test_empty_field_count():
    assert empty_field_count(LISTING) == 0
    assert empty_field_count({}) == 4
    assert (
        empty_field_count({"title": "  ", "description": "x", "features": [" "], "keywords": ""})
        == 3
    )


def test_metadata_consistency_detects_a_colour_mention():
    result = metadata_consistency(LISTING, {"baseColour": "Navy", "masterCategory": "Apparel"})
    assert result["colour_mentioned"] is True
    assert result["category_mentioned"] is False


def test_metadata_consistency_handles_absent_metadata():
    result = metadata_consistency(LISTING, {})
    assert result["colour_mentioned"] is None
    assert result["category_mentioned"] is None
