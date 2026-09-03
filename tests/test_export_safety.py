"""Sanitized export: an allowlist, and a leak scan that fails the write."""

from __future__ import annotations

import json

import pytest

from product_generator.export import (
    TELEMETRY_ALLOWLIST,
    SanitizeError,
    build_export,
    export_run,
    load_run,
    sanitize_result,
    scan_for_leaks,
)

RESULT = {
    "fixture_id": "shirt_001",
    "listing_id": "shirt_001::abc",
    "edge_case": None,
    "category": "Apparel",
    "status": "success",
    "listing": {
        "title": "Secret Draft Title",
        "description": "copy",
        "features": [],
        "keywords": "",
    },
    "quality": {"schema_valid": True, "quality_checks_passed": True, "title_length": 18},
    "telemetry": {
        "fixture_id": "shirt_001",
        "model": "gpt-4o",
        "status": "success",
        "latency_ms": 900.0,
        "prompt_tokens": 1200,
        "completion_tokens": 300,
        "total_tokens": 1500,
        "usage_available": True,
        "estimated_cost_usd": 0.006,
        "cost_status": "estimated",
        "response_id": "chatcmpl-private-id",
        "started_at": "2026-01-01T00:00:00+00:00",
    },
    "claim_candidates": [
        {"listing_id": "shirt_001::abc", "claim_type": "material", "review_status": "unreviewed"}
    ],
}

MANIFEST = {
    "run_id": "run_1",
    "model": "gpt-4o",
    "sdk_version": "2.35.1",
    "dataset_version": "v1",
    "dataset_commit": "abc123",
    "examples_attempted": 1,
    "examples_succeeded": 1,
    "examples_failed": 0,
    "budget": {"spent_usd": 0.006, "cost_status": "estimated"},
    "usage": {"total_tokens": 1500},
    "quality": {"listings": 1, "deterministic_pass": 1},
}


def _write_run(tmp_path, result=None, manifest=None):
    results_path = tmp_path / "run.jsonl"
    results_path.write_text(json.dumps(result or RESULT) + "\n")
    (tmp_path / "run_manifest.json").write_text(json.dumps(manifest or MANIFEST))
    return results_path


def test_sanitize_uses_an_allowlist():
    sanitized = sanitize_result(RESULT)
    assert set(sanitized["telemetry"]) == set(TELEMETRY_ALLOWLIST)
    assert "response_id" not in sanitized["telemetry"]
    assert "started_at" not in sanitized["telemetry"]


def test_generated_copy_is_not_published_by_default():
    sanitized = sanitize_result(RESULT)
    assert "listing" not in sanitized
    assert sanitized["listing_included"] is False
    assert "Secret Draft Title" not in json.dumps(sanitized)


def test_export_keeps_measurable_facts():
    export = build_export(MANIFEST, [RESULT])
    assert export["run_id"] == "run_1"
    assert export["usage"]["total_tokens"] == 1500
    assert export["latency"]["sample_count"] == 1
    assert export["examples_succeeded"] == 1


def test_export_reports_hallucination_as_not_measured():
    export = build_export(MANIFEST, [RESULT])
    assert export["hallucination"]["status"] == "not_measured"
    assert export["human_review"]["status"] == "not_measured"


def test_export_documents_what_it_excludes():
    export = build_export(MANIFEST, [RESULT])
    excluded = " ".join(export["excluded_from_export"]).lower()
    assert "image" in excluded and "credential" in excluded


def test_leak_scanner_catches_each_pattern():
    assert "api key" in scan_for_leaks("token sk-example-abcdefghijklmnopqrstuvwxyz")
    assert "base64 image payload" in scan_for_leaks("data:image/jpeg;base64," + "A" * 60)
    assert "authorization header" in scan_for_leaks("Authorization: Bearer abcdefghijklmnop")
    assert scan_for_leaks("nothing to see here") == []


def test_export_writes_a_clean_file(tmp_path):
    results_path = _write_run(tmp_path)
    destination = tmp_path / "out" / "summary.json"
    written = export_run(results_path, destination)

    text = written.read_text()
    assert "sk-" not in text
    assert "base64," not in text
    assert "chatcmpl-private-id" not in text
    json.loads(text)


def test_export_refuses_to_write_a_leak(tmp_path):
    leaky = {**RESULT, "error": "auth failed for sk-example-abcdefghijklmnopqrstuvwxyz01"}
    leaky["quality"] = None
    results_path = _write_run(tmp_path, result=leaky)

    # The error text is carried through by the manifest-independent path, so
    # force it into the export to prove the scanner is load-bearing.
    manifest = {**MANIFEST, "error_categories": {"sk-example-abcdefghijklmnopqrstuvwxyz01": 1}}
    (tmp_path / "run_manifest.json").write_text(json.dumps(manifest))

    with pytest.raises(SanitizeError, match="refusing to write"):
        export_run(results_path, tmp_path / "out.json")
    assert not (tmp_path / "out.json").exists()


def test_missing_results_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_run(tmp_path / "absent.jsonl")


def test_missing_manifest_raises(tmp_path):
    path = tmp_path / "run.jsonl"
    path.write_text(json.dumps(RESULT) + "\n")
    with pytest.raises(SanitizeError, match="manifest not found"):
        load_run(path)
