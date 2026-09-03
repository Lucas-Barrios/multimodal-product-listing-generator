"""Review schemas, the local store and aggregation.

The recurring assertion: no score exists until a person enters one, and no
aggregate appears until scores exist.
"""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from product_generator.review import summarize_run
from product_generator.review_schema import (
    RUBRIC_DIMENSIONS,
    ClaimReview,
    ListingReview,
    ReviewScores,
    StudyRecord,
    aggregate_reviews,
    blank_review_template,
    quadratic_weighted_agreement,
)
from product_generator.review_store import ReviewConflict, ReviewStore


def _review(reviewer="rev_a", listing="l1", **scores):
    return ListingReview(
        run_id="run_1",
        fixture_id="f1",
        listing_id=listing,
        reviewer_id=reviewer,
        scores=ReviewScores(**scores),
    )


# -- schema -------------------------------------------------------------


def test_blank_template_has_only_nulls():
    template = blank_review_template("run_1", "f1", "l1")
    for dimension in RUBRIC_DIMENSIONS:
        assert template[dimension] is None
    assert template["reviewed_at"] is None


def test_scores_default_to_none():
    scores = ReviewScores()
    assert not scores.any_rated
    assert not scores.complete
    assert all(getattr(scores, name) is None for name in RUBRIC_DIMENSIONS)


def test_scores_are_bounded():
    for value in (0, 6, -1):
        with pytest.raises(ValidationError):
            ReviewScores(visual_accuracy=value)


def test_reviewer_id_rejects_personal_information():
    for identifier in ("reviewer@example.com", "Jane Smith", "  "):
        with pytest.raises(ValidationError):
            _review(reviewer=identifier)


def test_reviewer_id_accepts_an_opaque_id():
    assert _review(reviewer="rev_01").reviewer_id == "rev_01"


def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError):
        ListingReview(run_id="r", fixture_id="f", listing_id="l", reviewer_id="rev_a", sneaky="x")


def test_claim_review_validates_status_and_type():
    with pytest.raises(ValidationError):
        ClaimReview(
            fixture_id="f", listing_id="l", claim_id="c", claim_text="x", review_status="maybe"
        )
    with pytest.raises(ValidationError):
        ClaimReview(
            fixture_id="f", listing_id="l", claim_id="c", claim_text="x", claim_type="vibes"
        )
    assert (
        ClaimReview(
            fixture_id="f",
            listing_id="l",
            claim_id="c",
            claim_text="x",
            review_status="not_verifiable",
        ).review_status
        == "not_verifiable"
    )


def test_study_record_rejects_personal_information_and_bad_conditions():
    with pytest.raises(ValidationError):
        StudyRecord(participant_id="a@b.com", fixture_id="f", condition="baseline")
    with pytest.raises(ValidationError):
        StudyRecord(participant_id="p001", fixture_id="f", condition="control")
    with pytest.raises(ValidationError):
        StudyRecord(participant_id="p001", fixture_id="f", condition="baseline", edit_count=-1)


def test_study_record_defaults_are_null():
    record = StudyRecord(participant_id="p001", fixture_id="f", condition="baseline")
    assert record.time_to_first_acceptable_seconds is None
    assert record.accepted is None
    assert record.quality_score is None


# -- aggregation --------------------------------------------------------


def test_no_reviews_reports_not_measured():
    result = aggregate_reviews([])
    assert result["status"] == "not_measured"
    assert result["reviewer_count"] == 0
    for dimension in RUBRIC_DIMENSIONS:
        assert result["dimensions"][dimension]["status"] == "not_measured"


def test_unrated_dimension_is_not_measured_rather_than_zero():
    result = aggregate_reviews([_review(visual_accuracy=4).model_dump()])
    assert result["dimensions"]["visual_accuracy"]["mean"] == 4
    assert result["dimensions"]["seo_relevance"]["status"] == "not_measured"
    assert result["dimensions"]["seo_relevance"]["mean"] is None


def test_aggregate_reports_distribution_and_counts():
    reviews = [
        _review(reviewer="rev_a", listing="l1", visual_accuracy=4).model_dump(),
        _review(reviewer="rev_a", listing="l2", visual_accuracy=2).model_dump(),
    ]
    dimension = aggregate_reviews(reviews)["dimensions"]["visual_accuracy"]
    assert dimension["n"] == 2
    assert dimension["mean"] == 3
    assert dimension["distribution"]["4"] == 1


def test_agreement_needs_two_reviewers():
    result = aggregate_reviews([_review(visual_accuracy=4).model_dump()])
    assert result["inter_rater_agreement"]["status"] == "not_measured"


def test_agreement_needs_overlapping_listings():
    reviews = [
        _review(reviewer="rev_a", listing="l1", visual_accuracy=4).model_dump(),
        _review(reviewer="rev_b", listing="l2", visual_accuracy=4).model_dump(),
    ]
    assert aggregate_reviews(reviews)["inter_rater_agreement"]["status"] == "not_measured"


def test_agreement_is_computed_where_reviewers_overlap():
    reviews = []
    for listing, (first, second) in zip(["l1", "l2", "l3"], [(4, 5), (3, 3), (5, 4)], strict=True):
        reviews.append(
            _review(reviewer="rev_a", listing=listing, visual_accuracy=first).model_dump()
        )
        reviews.append(
            _review(reviewer="rev_b", listing=listing, visual_accuracy=second).model_dump()
        )

    agreement = aggregate_reviews(reviews)["inter_rater_agreement"]
    assert agreement["status"] == "measured"
    assert agreement["overlapping_listings"] == 3
    assert 0 < agreement["per_dimension"]["visual_accuracy"] <= 1


def test_weighted_agreement_treats_near_misses_as_near_agreement():
    close = quadratic_weighted_agreement([4, 4], [5, 5])
    far = quadratic_weighted_agreement([1, 1], [5, 5])
    assert close > far
    assert quadratic_weighted_agreement([4], [5]) is None
    assert quadratic_weighted_agreement([], []) is None


def test_aggregate_never_claims_representativeness():
    result = aggregate_reviews([_review(visual_accuracy=5).model_dump()])
    assert "not" in result["note"] and "representative" in result["note"]


# -- store --------------------------------------------------------------


def test_store_saves_and_reloads(tmp_path):
    store = ReviewStore(tmp_path)
    store.save_review(_review(visual_accuracy=4))
    assert len(store.load_reviews()) == 1
    assert store.get_review("rev_a", "l1")["scores"]["visual_accuracy"] == 4


def test_store_refuses_accidental_overwrite(tmp_path):
    store = ReviewStore(tmp_path)
    store.save_review(_review(visual_accuracy=4))
    with pytest.raises(ReviewConflict, match="already reviewed"):
        store.save_review(_review(visual_accuracy=5))
    store.save_review(_review(visual_accuracy=5), overwrite=True)
    assert store.get_review("rev_a", "l1")["scores"]["visual_accuracy"] == 5
    assert len(store.load_reviews()) == 1


def test_store_supports_resume(tmp_path):
    store = ReviewStore(tmp_path)
    store.save_review(_review(listing="l1", visual_accuracy=4))
    assert store.reviewed_listing_ids("rev_a") == {"l1"}
    assert store.progress("rev_a", 3) == {
        "reviewer_id": "rev_a",
        "reviewed": 1,
        "total": 3,
        "remaining": 2,
        "complete": False,
    }


def test_store_tolerates_a_corrupt_file(tmp_path):
    (tmp_path / "reviews.json").write_text("{not json")
    assert ReviewStore(tmp_path).load_reviews() == []


def test_store_replaces_a_claim_verdict_rather_than_duplicating(tmp_path):
    store = ReviewStore(tmp_path)
    claim = {
        "fixture_id": "f",
        "listing_id": "l",
        "claim_id": "c1",
        "claim_text": "cotton",
        "claim_type": "material",
        "review_status": "unreviewed",
    }
    store.save_claims([claim])
    store.save_claims([{**claim, "review_status": "unsupported"}])
    rows = store.load_claims()
    assert len(rows) == 1
    assert rows[0]["review_status"] == "unsupported"


def test_store_rejects_an_invalid_claim(tmp_path):
    with pytest.raises(ValidationError):
        ReviewStore(tmp_path).save_claims([{"fixture_id": "f"}])


# -- run summary --------------------------------------------------------


def test_summary_of_an_unreviewed_run_reports_not_measured(tmp_path):
    (tmp_path / "run.jsonl").write_text(
        json.dumps({"fixture_id": "f1", "listing_id": "l1", "claim_candidates": []}) + "\n"
    )
    (tmp_path / "run_manifest.json").write_text(json.dumps({"run_id": "r1", "model": "gpt-4o"}))

    summary = summarize_run(tmp_path)
    assert summary["human_review"]["status"] == "not_measured"
    assert summary["hallucination"]["status"] == "not_measured"
    assert summary["listings_available"] == 1
