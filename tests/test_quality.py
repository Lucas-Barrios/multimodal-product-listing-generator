"""Deterministic quality reporting."""

from __future__ import annotations

from product_generator.models import ProductListing
from product_generator.quality import aggregate_quality, quality_report


class TestQualityReport:
    def test_conforming_listing_passes_every_check(self, valid_listing_payload):
        report = quality_report(ProductListing.model_validate(valid_listing_payload))
        assert report["schema_valid"] is True
        assert report["quality_checks_passed"] is True
        assert report["description_word_count"] == 164
        assert report["feature_count"] == 6
        assert report["keyword_count"] == 12
        assert report["title_under_60_chars"] is True

    def test_accepts_a_raw_dict(self, valid_listing_payload):
        assert quality_report(valid_listing_payload)["quality_checks_passed"] is True

    def test_counts_are_computed_not_trusted(self, valid_listing_payload):
        """Derived values come from the text itself, not from any claimed value."""
        payload = {**valid_listing_payload, "features": ["a", "b", "c", "d", "e"]}
        assert quality_report(payload)["feature_count"] == 5

    def test_invalid_listing_reports_failure_without_raising(self):
        report = quality_report({"title": "", "description": "", "features": []})
        assert report["schema_valid"] is False
        assert report["quality_checks_passed"] is False
        assert "schema_error" in report

    def test_over_long_title_fails_the_length_check(self, valid_listing_payload):
        report = quality_report({**valid_listing_payload, "title": "x" * 61})
        assert report["title_under_60_chars"] is False
        assert report["quality_checks_passed"] is False

    def test_short_description_fails_the_word_check(self, valid_listing_payload):
        report = quality_report({**valid_listing_payload, "description": "three words here"})
        assert report["description_word_count"] == 3
        assert report["checks"]["description_word_count_in_range"] is False

    def test_non_dict_input_is_handled(self):
        assert quality_report("garbage")["schema_valid"] is False


class TestAggregateQuality:
    def test_empty_input_reports_no_statistics(self):
        aggregate = aggregate_quality([])
        assert aggregate["listings"] == 0
        assert aggregate["pass_rate"] is None

    def test_aggregates_pass_rate_and_means(self, valid_listing_payload):
        good = quality_report(valid_listing_payload)
        bad = quality_report({**valid_listing_payload, "title": "x" * 61})
        aggregate = aggregate_quality([good, bad])
        assert aggregate["listings"] == 2
        assert aggregate["passed"] == 1
        assert aggregate["pass_rate"] == 0.5
        assert aggregate["mean_feature_count"] == 6.0
