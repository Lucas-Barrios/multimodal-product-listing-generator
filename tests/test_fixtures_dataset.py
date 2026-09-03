"""The evaluation fixture set: integrity, determinism and provenance."""

from __future__ import annotations

import json

import pytest

from product_generator.fixtures import (
    Dataset,
    DatasetError,
    Fixture,
    dataset_commit,
    load_dataset,
    render_fixture_image,
)
from product_generator.parsing import encode_image


def test_dataset_v1_loads_with_enough_fixtures():
    dataset = load_dataset("v1")
    assert dataset.version == "v1"
    assert len(dataset) >= 10, "a meaningful local benchmark needs at least 10 fixtures"


def test_every_fixture_declares_a_licence_and_annotation_status():
    for fixture in load_dataset("v1").fixtures:
        assert fixture.license, f"{fixture.fixture_id} has no licence"
        assert fixture.annotation_status in ("draft", "reviewed", "final")


def test_required_edge_cases_are_covered():
    edge_cases = {f.edge_case for f in load_dataset("v1").fixtures if f.edge_case}
    for required in ("low resolution", "ambiguous material", "unusual crop", "incomplete metadata"):
        assert required in edge_cases, f"missing edge case: {required}"


def test_fixtures_cover_varied_colours_and_categories():
    fixtures = load_dataset("v1").fixtures
    colours = {f.product_metadata["baseColour"] for f in fixtures}
    categories = {f.product_metadata["masterCategory"] for f in fixtures}
    patterns = {f.image_spec.get("pattern") for f in fixtures}
    assert len(colours) >= 6
    assert len(categories) >= 3
    assert len(patterns) >= 3


def test_every_fixture_renders_and_validates_as_a_product():
    for fixture in load_dataset("v1").fixtures:
        product = fixture.to_product()
        assert product.product_name
        assert product.image.size[0] > 0


def test_rendering_is_deterministic():
    fixture = load_dataset("v1").get("shirt_001")
    assert encode_image(fixture.render_image()) == encode_image(fixture.render_image())


def test_fixtures_record_unverifiable_facts():
    """A fixture must say what CANNOT be checked, not only what can."""
    dataset = load_dataset("v1")
    unverifiable = [
        fact
        for fixture in dataset.fixtures
        for fact in fixture.reference_facts
        if not fact.verifiable
    ]
    assert unverifiable, "the guide depends on documented unverifiable claims"


def test_take_is_deterministic_and_ordered():
    dataset = load_dataset("v1")
    assert [f.fixture_id for f in dataset.take(3)] == [f.fixture_id for f in dataset.take(3)]
    assert dataset.take(3) == dataset.fixtures[:3]


def test_take_rejects_a_negative_count():
    with pytest.raises(ValueError):
        load_dataset("v1").take(-1)


def test_missing_dataset_version_raises():
    with pytest.raises(DatasetError, match="not found"):
        load_dataset("does-not-exist")


def test_malformed_dataset_raises(tmp_path):
    bad = tmp_path / "dataset_bad.json"
    bad.write_text("{not json")
    with pytest.raises(DatasetError, match="not valid JSON"):
        load_dataset("bad", path=bad)


def test_empty_dataset_raises(tmp_path):
    empty = tmp_path / "dataset_empty.json"
    empty.write_text(json.dumps({"fixtures": []}))
    with pytest.raises(DatasetError, match="no fixtures"):
        load_dataset("empty", path=empty)


def test_duplicate_fixture_ids_rejected(tmp_path):
    entry = {
        "fixture_id": "dup",
        "image": {"width": 10, "height": 10, "colour": [1, 2, 3]},
        "product_metadata": {},
        "reference_facts": [],
    }
    path = tmp_path / "dataset_dup.json"
    path.write_text(json.dumps({"fixtures": [entry, dict(entry)]}))
    with pytest.raises(DatasetError, match="unique"):
        load_dataset("dup", path=path)


def test_fixture_missing_field_raises():
    with pytest.raises(DatasetError, match="missing required field"):
        Fixture.from_dict({"fixture_id": "x"})


def test_unknown_pattern_rejected():
    with pytest.raises(DatasetError, match="unknown pattern"):
        render_fixture_image({"width": 10, "height": 10, "colour": [0, 0, 0], "pattern": "plaid"})


def test_bad_dimensions_rejected():
    with pytest.raises(DatasetError, match="positive"):
        render_fixture_image({"width": 0, "height": 10, "colour": [0, 0, 0]})


def test_bad_colour_rejected():
    with pytest.raises(DatasetError, match="three channels"):
        render_fixture_image({"width": 10, "height": 10, "colour": [1, 2]})


def test_dataset_commit_is_a_string_or_unavailable(tmp_path):
    assert isinstance(dataset_commit(tmp_path / "missing.json"), str)


def test_get_unknown_fixture_raises():
    with pytest.raises(KeyError):
        load_dataset("v1").get("nope")


def test_repository_contains_no_committed_image_binaries():
    """Fixtures are parametric on purpose: no blobs, no licence ambiguity."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "fixtures"
    binaries = [
        p for p in root.rglob("*") if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
    ]
    assert binaries == [], f"unexpected image binaries committed: {binaries}"


def test_dataset_is_a_frozen_value_object():
    dataset = load_dataset("v1")
    assert isinstance(dataset, Dataset)
    with pytest.raises(AttributeError):
        dataset.version = "v2"  # type: ignore[misc]
