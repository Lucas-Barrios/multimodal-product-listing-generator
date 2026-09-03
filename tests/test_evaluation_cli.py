"""The evaluation CLI's live, export and presentation paths.

Every test here runs with sockets blocked, so any path that reached the network
would fail rather than pass quietly.
"""

from __future__ import annotations

import json

import pytest

from product_generator.evaluation import (
    EXIT_BAD_CONFIG,
    EXIT_OK,
    EXIT_REFUSED,
    _print_live_summary,
    _print_plan,
    build_parser,
    main,
)
from product_generator.fixtures import load_dataset
from product_generator.live_benchmark import LiveConfig, plan_run
from product_generator.pricing import ModelPricing

PRICED = ModelPricing("gpt-4o", 2.5, 10.0, "2026-01-01", "test fixture")


def test_parser_defaults_are_offline():
    args = build_parser().parse_args([])
    assert args.live is False
    assert args.dry_run is False
    assert args.max_cost_usd is None
    assert args.max_examples is None


def test_plan_output_states_cost_is_unavailable(capsys):
    plan = plan_run(
        LiveConfig(model="gpt-4o", max_examples=3, max_cost_usd=1.0), load_dataset("v1")
    )
    _print_plan(plan, live=False)
    output = capsys.readouterr().out
    assert "unavailable" in output
    assert "Budget ceiling" in output


def test_plan_output_shows_configured_pricing(capsys, monkeypatch):
    import product_generator.live_benchmark as module

    monkeypatch.setattr(module, "load_pricing", lambda model, path=None: PRICED)
    plan = plan_run(
        LiveConfig(model="gpt-4o", max_examples=3, max_cost_usd=1.0), load_dataset("v1")
    )
    _print_plan(plan, live=True)
    output = capsys.readouterr().out
    assert "effective 2026-01-01" in output
    assert "LIVE MODE" in output


def test_live_summary_never_claims_human_results(capsys):
    manifest = {
        "run_id": "run_1",
        "model": "gpt-4o",
        "sdk_version": "2.35.1",
        "dataset_version": "v1",
        "dataset_commit": "abcdef1234567890",
        "examples_attempted": 2,
        "examples_succeeded": 2,
        "examples_failed": 0,
        "usage": {"total_tokens": 3000},
        "budget": {
            "spent_usd": 0.01,
            "max_cost_usd": 1.0,
            "cost_status": "estimated",
            "stopped_reason": None,
        },
        "latency": {
            "median_ms": 900.0,
            "p95_ms": None,
            "p95_status": "sample_too_small",
            "sample_count": 2,
        },
        "retries": {"total_retries": 0},
        "results_file": "evaluation/runs/live_run.jsonl",
    }
    _print_live_summary(manifest)
    output = capsys.readouterr().out
    assert "NOT measured" in output
    assert "human review" in output
    assert "sample_too_small" in output


def test_live_summary_reports_unavailable_cost(capsys):
    manifest = {
        "run_id": "r",
        "model": "m",
        "sdk_version": "1",
        "dataset_version": "v1",
        "dataset_commit": "abc",
        "examples_attempted": 1,
        "examples_succeeded": 1,
        "examples_failed": 0,
        "usage": {"total_tokens": None},
        "budget": {
            "spent_usd": 0.0,
            "max_cost_usd": 1.0,
            "cost_status": "unavailable",
            "stopped_reason": "halted",
        },
        "latency": {
            "median_ms": None,
            "p95_ms": None,
            "p95_status": "not_measured",
            "sample_count": 0,
        },
        "retries": {"total_retries": 0},
        "results_file": "x",
    }
    _print_live_summary(manifest)
    output = capsys.readouterr().out
    assert "unavailable" in output
    assert "Stopped early" in output


def test_live_run_writes_results_and_manifest(tmp_path, monkeypatch, capsys):
    """The full CLI live path, driven against the offline fake."""
    import product_generator.evaluation as evaluation
    import product_generator.live_benchmark as module

    monkeypatch.setattr(module, "load_pricing", lambda model, path=None: PRICED)
    monkeypatch.setattr(module, "read_api_key", lambda: "sk-example-test-key-not-real-01234")
    monkeypatch.setattr(evaluation, "_run_live", evaluation._run_live)

    from product_generator.mock import FakeOpenAIClient
    from product_generator.openai_client import OpenAIClient

    monkeypatch.setattr(
        module,
        "build_openai_client",
        lambda **kwargs: OpenAIClient(
            client=FakeOpenAIClient(), model=kwargs.get("model", "gpt-4o")
        ),
        raising=False,
    )
    monkeypatch.setattr(
        "product_generator.openai_client.build_openai_client",
        lambda **kwargs: OpenAIClient(
            client=FakeOpenAIClient(), model=kwargs.get("model", "gpt-4o")
        ),
    )

    output = tmp_path / "run.jsonl"
    code = main(
        [
            "--live",
            "--confirm-live",
            "--model",
            "gpt-4o",
            "--dataset-version",
            "v1",
            "--max-examples",
            "2",
            "--max-cost-usd",
            "1.00",
            "--output",
            str(output),
        ]
    )
    assert code == EXIT_OK
    assert output.exists()

    manifest = json.loads((tmp_path / "run_manifest.json").read_text())
    assert manifest["examples_succeeded"] == 2
    assert manifest["human_review"]["status"] == "not_measured"

    text = output.read_text()
    assert "base64," not in text and "sk-" not in text


def test_live_run_refuses_an_unknown_dataset_version(capsys, monkeypatch):
    import product_generator.live_benchmark as module

    monkeypatch.setattr(module, "read_api_key", lambda: "sk-example-test-key-not-real-01234")
    code = main(
        [
            "--live",
            "--confirm-live",
            "--model",
            "gpt-4o",
            "--dataset-version",
            "v99",
            "--max-examples",
            "1",
            "--max-cost-usd",
            "1.0",
        ]
    )
    assert code == EXIT_REFUSED
    assert "not found" in capsys.readouterr().err


def test_live_run_refuses_when_over_budget(capsys, monkeypatch):
    import product_generator.live_benchmark as module

    monkeypatch.setattr(module, "load_pricing", lambda model, path=None: PRICED)
    monkeypatch.setattr(module, "read_api_key", lambda: "sk-example-test-key-not-real-01234")
    code = main(
        [
            "--live",
            "--confirm-live",
            "--model",
            "gpt-4o",
            "--max-examples",
            "10",
            "--max-cost-usd",
            "0.001",
        ]
    )
    assert code == EXIT_REFUSED
    assert "exceeds" in capsys.readouterr().err


def test_dry_run_over_budget_exits_non_zero(monkeypatch):
    import product_generator.live_benchmark as module

    monkeypatch.setattr(module, "load_pricing", lambda model, path=None: PRICED)
    code = main(
        [
            "--live",
            "--dry-run",
            "--model",
            "gpt-4o",
            "--max-examples",
            "10",
            "--max-cost-usd",
            "0.001",
        ]
    )
    assert code == EXIT_REFUSED


def test_export_subcommand(tmp_path, capsys):
    results = tmp_path / "run.jsonl"
    results.write_text(
        json.dumps(
            {
                "fixture_id": "f1",
                "listing_id": "l1",
                "status": "success",
                "telemetry": {
                    "fixture_id": "f1",
                    "model": "m",
                    "status": "success",
                    "latency_ms": 10.0,
                },
                "quality": {"schema_valid": True},
            }
        )
        + "\n"
    )
    (tmp_path / "run_manifest.json").write_text(json.dumps({"run_id": "r1"}))

    destination = tmp_path / "export.json"
    assert main(["--export-run", str(results), "--export-to", str(destination)]) == EXIT_OK
    assert json.loads(destination.read_text())["run_id"] == "r1"
    assert "written to" in capsys.readouterr().out


def test_export_of_a_missing_run_fails_cleanly(tmp_path, capsys):
    code = main(
        ["--export-run", str(tmp_path / "absent.jsonl"), "--export-to", str(tmp_path / "o.json")]
    )
    assert code == EXIT_BAD_CONFIG
    assert "error" in capsys.readouterr().err


def test_offline_evaluation_rejects_bad_arguments(tmp_path, capsys):
    assert main(["--num-products", "0"]) == EXIT_BAD_CONFIG
    assert main(["--input", str(tmp_path / "absent.json")]) == EXIT_BAD_CONFIG
    assert "error" in capsys.readouterr().err


@pytest.mark.parametrize("flag", ["--live", "--dry-run"])
def test_live_flags_never_run_the_offline_path(flag, monkeypatch, capsys):
    """A live flag must not silently fall through to the offline evaluation."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *args, **kwargs: False)
    main([flag, "--model", "gpt-4o", "--max-examples", "1", "--max-cost-usd", "0.1"])
    assert "Deterministic evaluation" not in capsys.readouterr().out
