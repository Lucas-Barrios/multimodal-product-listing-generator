"""Input and output schema validation, including every quality constraint."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from product_generator.models import (
    DESCRIPTION_MIN_WORDS,
    ProductData,
    ProductListing,
    count_words,
    split_keywords,
)


class TestProductData:
    def test_accepts_dataset_aliases(self, product_dict):
        product = ProductData.model_validate(product_dict)
        assert product.product_name == "Turtle Check Men Navy Blue Shirt"
        assert product.category == "Apparel"
        assert product.base_colour == "Navy Blue"

    def test_additional_info_joins_descriptive_fields(self, product):
        assert product.additional_info == "Navy Blue, Fall, Casual"

    def test_defaults_price_when_absent(self, product):
        assert product.price == pytest.approx(49.99)

    def test_price_override_is_respected(self, product_dict):
        product = ProductData.model_validate({**product_dict, "price": 12.5})
        assert product.price == pytest.approx(12.5)

    @pytest.mark.parametrize(
        "field",
        ["id", "productDisplayName", "masterCategory", "baseColour", "season", "usage"],
    )
    def test_missing_required_field_is_rejected(self, product_dict, field):
        payload = {k: v for k, v in product_dict.items() if k != field}
        with pytest.raises(ValidationError):
            ProductData.model_validate(payload)

    def test_missing_image_is_rejected(self, product_dict):
        payload = {k: v for k, v in product_dict.items() if k != "image"}
        with pytest.raises(ValidationError):
            ProductData.model_validate(payload)

    @pytest.mark.parametrize("bad_id", [0, -1])
    def test_non_positive_id_is_rejected(self, product_dict, bad_id):
        with pytest.raises(ValidationError):
            ProductData.model_validate({**product_dict, "id": bad_id})

    def test_non_numeric_id_is_rejected(self, product_dict):
        with pytest.raises(ValidationError):
            ProductData.model_validate({**product_dict, "id": "not-a-number"})

    @pytest.mark.parametrize("bad_price", [0, -5.0])
    def test_non_positive_price_is_rejected(self, product_dict, bad_price):
        with pytest.raises(ValidationError):
            ProductData.model_validate({**product_dict, "price": bad_price})

    def test_blank_text_is_rejected(self, product_dict):
        with pytest.raises(ValidationError):
            ProductData.model_validate({**product_dict, "season": "   "})

    def test_text_is_stripped(self, product_dict):
        product = ProductData.model_validate({**product_dict, "season": "  Fall  "})
        assert product.season == "Fall"

    def test_image_without_save_method_is_rejected(self, product_dict):
        with pytest.raises(ValidationError, match="save"):
            ProductData.model_validate({**product_dict, "image": "not-an-image"})

    def test_none_image_is_rejected(self, product_dict):
        with pytest.raises(ValidationError):
            ProductData.model_validate({**product_dict, "image": None})


class TestHelpers:
    def test_count_words_ignores_punctuation_and_spacing(self):
        assert count_words("A  well-made,   simple shirt.") == 4

    def test_count_words_handles_empty(self):
        assert count_words("") == 0

    def test_split_keywords_deduplicates_case_insensitively(self):
        assert split_keywords("Shirt, shirt , blue,, ") == ["Shirt", "blue"]

    def test_split_keywords_accepts_a_list(self):
        assert split_keywords(["a", " b ", ""]) == ["a", "b"]


class TestProductListing:
    def test_valid_listing_is_accepted(self, valid_listing_payload):
        listing = ProductListing.model_validate(valid_listing_payload)
        assert listing.title == "Turtle Check Men Navy Blue Shirt"
        assert len(listing.keyword_terms) == 12

    def test_empty_title_is_rejected(self, valid_listing_payload):
        with pytest.raises(ValidationError, match="title must not be empty"):
            ProductListing.model_validate({**valid_listing_payload, "title": "  "})

    def test_title_over_60_chars_is_rejected(self, valid_listing_payload):
        with pytest.raises(ValidationError, match="at most 60 characters"):
            ProductListing.model_validate({**valid_listing_payload, "title": "x" * 61})

    def test_title_of_exactly_60_chars_is_accepted(self, valid_listing_payload):
        listing = ProductListing.model_validate({**valid_listing_payload, "title": "x" * 60})
        assert len(listing.title) == 60

    def test_short_description_is_rejected(self, valid_listing_payload):
        with pytest.raises(ValidationError, match="150-200"):
            ProductListing.model_validate({**valid_listing_payload, "description": "too short"})

    def test_long_description_is_rejected(self, valid_listing_payload):
        with pytest.raises(ValidationError, match="150-200"):
            ProductListing.model_validate({**valid_listing_payload, "description": "word " * 250})

    def test_description_at_lower_boundary_is_accepted(self, valid_listing_payload):
        listing = ProductListing.model_validate(
            {**valid_listing_payload, "description": "word " * DESCRIPTION_MIN_WORDS}
        )
        assert count_words(listing.description) == DESCRIPTION_MIN_WORDS

    def test_empty_description_is_rejected(self, valid_listing_payload):
        with pytest.raises(ValidationError, match="must not be empty"):
            ProductListing.model_validate({**valid_listing_payload, "description": " "})

    @pytest.mark.parametrize("count", [4, 8])
    def test_feature_count_outside_range_is_rejected(self, valid_listing_payload, count):
        with pytest.raises(ValidationError, match="5-7 items"):
            ProductListing.model_validate(
                {**valid_listing_payload, "features": [f"f{i}" for i in range(count)]}
            )

    def test_empty_feature_item_is_rejected(self, valid_listing_payload):
        features = ["a", "b", "c", "d", "  "]
        with pytest.raises(ValidationError, match="empty items"):
            ProductListing.model_validate({**valid_listing_payload, "features": features})

    @pytest.mark.parametrize("count", [9, 16])
    def test_keyword_count_outside_range_is_rejected(self, valid_listing_payload, count):
        keywords = ", ".join(f"kw{i}" for i in range(count))
        with pytest.raises(ValidationError, match="10-15 distinct"):
            ProductListing.model_validate({**valid_listing_payload, "keywords": keywords})

    def test_duplicate_keywords_do_not_count_twice(self, valid_listing_payload):
        keywords = ", ".join(["dup"] * 12)
        with pytest.raises(ValidationError, match="10-15 distinct"):
            ProductListing.model_validate({**valid_listing_payload, "keywords": keywords})

    def test_unexpected_field_is_rejected(self, valid_listing_payload):
        with pytest.raises(ValidationError):
            ProductListing.model_validate({**valid_listing_payload, "unexpected": "value"})

    def test_missing_field_is_rejected(self, valid_listing_payload):
        payload = {k: v for k, v in valid_listing_payload.items() if k != "features"}
        with pytest.raises(ValidationError):
            ProductListing.model_validate(payload)
