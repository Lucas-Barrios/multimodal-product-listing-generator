"""The package's lazy public API."""

from __future__ import annotations

import pytest

import product_generator


@pytest.mark.parametrize("name", product_generator.__all__)
def test_every_exported_name_resolves(name):
    assert getattr(product_generator, name) is not None


def test_exports_are_the_expected_objects():
    from product_generator.models import ProductData
    from product_generator.openai_client import OpenAIClient
    from product_generator.pipeline import run_pipeline
    from product_generator.quality import quality_report

    assert product_generator.ProductData is ProductData
    assert product_generator.OpenAIClient is OpenAIClient
    assert product_generator.run_pipeline is run_pipeline
    assert product_generator.quality_report is quality_report


def test_unknown_attribute_raises_attribute_error():
    with pytest.raises(AttributeError, match="no attribute"):
        _ = product_generator.does_not_exist


def test_version_is_exposed():
    assert product_generator.__version__ == "1.0.0"
