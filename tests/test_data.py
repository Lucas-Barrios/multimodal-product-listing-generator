"""Product source loading: local fixtures and the HuggingFace adapter."""

from __future__ import annotations

import json
import sys
import types

import pytest

from product_generator.data import (
    SAMPLE_PRODUCTS,
    load_fixture_products,
    load_huggingface_products,
    take,
)
from product_generator.models import ProductData


class TestFixtureLoading:
    def test_loads_the_bundled_fixture(self):
        products = load_fixture_products()
        assert len(products) == 3
        assert all(isinstance(product, ProductData) for product in products)

    def test_generates_images_from_the_declared_spec(self):
        product = load_fixture_products()[0]
        assert product.image.size == (60, 80)

    def test_image_generation_is_deterministic(self):
        first = load_fixture_products()[0].image.tobytes()
        second = load_fixture_products()[0].image.tobytes()
        assert first == second

    def test_price_override_applies_to_every_product(self):
        products = load_fixture_products(price=7.25)
        assert all(product.price == pytest.approx(7.25) for product in products)

    def test_defaults_the_image_spec_when_absent(self, tmp_path):
        record = json.loads(SAMPLE_PRODUCTS.read_text())[0]
        record.pop("image")
        path = tmp_path / "no_image_spec.json"
        path.write_text(json.dumps([record]))
        assert load_fixture_products(path)[0].image.size == (60, 80)

    def test_invalid_fixture_record_is_rejected(self, tmp_path):
        from pydantic import ValidationError

        path = tmp_path / "bad.json"
        path.write_text(json.dumps([{"id": 1}]))
        with pytest.raises(ValidationError):
            load_fixture_products(path)


class TestTake:
    def test_takes_the_requested_count(self):
        assert len(take([1, 2, 3], 2)) == 2

    def test_tolerates_a_short_source(self):
        assert take([1], 10) == [1]

    def test_zero_is_allowed(self):
        assert take([1, 2], 0) == []

    def test_negative_is_rejected(self):
        with pytest.raises(ValueError):
            take([], -1)


class TestHuggingFaceAdapter:
    """The adapter is exercised against a stub, never the real network."""

    @pytest.fixture
    def stub_datasets(self, monkeypatch, sample_image):
        rows = [
            {
                "id": 15970,
                "productDisplayName": "Turtle Check Men Navy Blue Shirt",
                "masterCategory": "Apparel",
                "baseColour": "Navy Blue",
                "season": "Fall",
                "usage": "Casual",
                "image": sample_image,
            }
        ]
        calls = {}

        def load_dataset(name, split):
            calls["name"] = name
            calls["split"] = split
            return rows

        module = types.ModuleType("datasets")
        module.load_dataset = load_dataset
        monkeypatch.setitem(sys.modules, "datasets", module)
        return calls

    def test_maps_dataset_rows_to_validated_products(self, stub_datasets):
        products = load_huggingface_products()
        assert len(products) == 1
        assert products[0].product_name == "Turtle Check Men Navy Blue Shirt"

    def test_requests_the_configured_dataset_and_split(self, stub_datasets):
        load_huggingface_products(dataset_name="my/dataset", split="train[:2]")
        assert stub_datasets["name"] == "my/dataset"
        assert stub_datasets["split"] == "train[:2]"

    def test_applies_the_price_override(self, stub_datasets):
        assert load_huggingface_products(price=3.5)[0].price == pytest.approx(3.5)

    def test_defaults_the_price_when_the_row_has_none(self, stub_datasets):
        assert load_huggingface_products()[0].price == pytest.approx(49.99)
