"""Sanitized export of a live run for publication.

Raw run files stay local. This module produces the version that is safe to
commit: aggregate statistics, quality distributions and telemetry, with an
allowlist rather than a denylist deciding what survives. A denylist forgets the
field somebody adds next month; an allowlist drops it by default.

The output is scanned before it is written, so a leak fails the export instead
of reaching a file.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .claims import aggregate_claims
from .telemetry import summarize_latency

#: The only telemetry fields that may be published.
TELEMETRY_ALLOWLIST = (
    "fixture_id",
    "model",
    "status",
    "latency_ms",
    "attempts",
    "retries",
    "error_category",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "usage_available",
    "estimated_cost_usd",
    "cost_status",
)

#: Patterns that must never appear in an exported file.
_LEAK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("api key", re.compile(r"sk-[A-Za-z0-9_-]{16,}")),
    ("base64 image payload", re.compile(r"base64,[A-Za-z0-9+/]{40,}")),
    ("authorization header", re.compile(r"(?i)authorization\s*[:=]\s*\S+")),
    ("bearer token", re.compile(r"(?i)bearer\s+[A-Za-z0-9._-]{16,}")),
    ("long opaque blob", re.compile(r"[A-Za-z0-9+/]{200,}={0,2}")),
)


class SanitizeError(ValueError):
    """Raised when an export would leak something, or its input is unusable."""


def scan_for_leaks(text: str) -> list[str]:
    """Return the names of every leak pattern found in ``text``."""
    return [name for name, pattern in _LEAK_PATTERNS if pattern.search(text)]


def sanitize_result(result: dict[str, Any]) -> dict[str, Any]:
    """Reduce one result row to publishable fields via the allowlist."""
    telemetry = result.get("telemetry", {})
    quality = result.get("quality", {})

    return {
        "fixture_id": result.get("fixture_id"),
        "edge_case": result.get("edge_case"),
        "category": result.get("category"),
        "status": result.get("status"),
        "telemetry": {key: telemetry.get(key) for key in TELEMETRY_ALLOWLIST},
        "quality": {
            "schema_valid": quality.get("schema_valid"),
            "quality_checks_passed": quality.get("quality_checks_passed"),
            "title_length": quality.get("title_length"),
            "description_word_count": quality.get("description_word_count"),
            "feature_count": quality.get("feature_count"),
            "keyword_count": quality.get("keyword_count"),
            "empty_field_count": quality.get("empty_field_count"),
        }
        if quality
        else None,
        "metadata_consistency": result.get("metadata_consistency"),
        "claim_candidate_count": len(result.get("claim_candidates") or []),
        # Generated copy is intentionally omitted: a run's listing text is the
        # model's output on the owner's account and is not published by default.
        "listing_included": False,
    }


def load_run(results_path: Path | str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Load a run's manifest and JSONL results."""
    path = Path(results_path)
    if not path.is_file():
        raise FileNotFoundError(f"run results not found: {path}")

    results = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    manifest_path = path.with_name(path.stem + "_manifest.json")
    if not manifest_path.is_file():
        raise SanitizeError(f"run manifest not found beside results: {manifest_path}")
    manifest = json.loads(manifest_path.read_text())

    return manifest, results


def build_export(manifest: dict[str, Any], results: list[dict[str, Any]]) -> dict[str, Any]:
    """Assemble the publishable summary for a run."""
    sanitized = [sanitize_result(result) for result in results]
    latencies = [
        row["telemetry"]["latency_ms"]
        for row in sanitized
        if row["status"] == "success" and row["telemetry"]["latency_ms"] is not None
    ]
    all_claims = [claim for result in results for claim in (result.get("claim_candidates") or [])]

    return {
        "export_kind": "sanitized live benchmark summary",
        "measurement_labels": "see docs/measurement_policy.md",
        "run_id": manifest.get("run_id"),
        "model": manifest.get("model"),
        "sdk_version": manifest.get("sdk_version"),
        "dataset_version": manifest.get("dataset_version"),
        "dataset_commit": manifest.get("dataset_commit"),
        "started_at": manifest.get("started_at"),
        "finished_at": manifest.get("finished_at"),
        "examples_attempted": manifest.get("examples_attempted"),
        "examples_succeeded": manifest.get("examples_succeeded"),
        "examples_failed": manifest.get("examples_failed"),
        "failure_rate": manifest.get("failure_rate"),
        "error_categories": manifest.get("error_categories"),
        "usage": manifest.get("usage"),
        "cost": manifest.get("budget"),
        "pricing": manifest.get("pricing"),
        "latency": summarize_latency(latencies),
        "retries": manifest.get("retries"),
        "deterministic_quality": manifest.get("quality"),
        "hallucination": aggregate_claims(all_claims),
        "human_review": {
            "status": "not_measured",
            "note": (
                "A benchmark run records no human judgement. Visual accuracy and "
                "hallucination rate stay unreported until reviews exist."
            ),
        },
        "per_fixture": sanitized,
        "excluded_from_export": [
            "generated listing text",
            "image payloads",
            "prompts",
            "response bodies",
            "credentials and headers",
            "provider response ids",
        ],
    }


def export_run(results_path: Path | str, destination: Path | str) -> Path:
    """Write a sanitized export, refusing if the output would leak anything."""
    manifest, results = load_run(results_path)
    export = build_export(manifest, results)

    text = json.dumps(export, indent=2)
    leaks = scan_for_leaks(text)
    if leaks:
        raise SanitizeError(
            "refusing to write export: it would contain " + ", ".join(sorted(set(leaks)))
        )

    output = Path(destination)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text)
    return output
