"""Safety guards on the live benchmark.

These are the tests that keep the project honest about money. Every one of them
runs with sockets blocked by the autouse fixture in conftest, so a guard that
silently stopped working would show up as a network error, not a pass.
"""

from __future__ import annotations

import json

import pytest

from product_generator.evaluation import main as evaluate_main
from product_generator.fixtures import load_dataset
from product_generator.live_benchmark import (
    ASSUMED_PROMPT_TOKENS,
    MAX_CONCURRENCY,
    LiveBenchmarkError,
    LiveConfig,
    LiveRunner,
    _execute,
    check_preconditions,
    plan_run,
    read_api_key,
    run_live_benchmark,
)
from product_generator.mock import FakeOpenAIClient
from product_generator.openai_client import OpenAIClient
from product_generator.pricing import ModelPricing
from product_generator.telemetry import BudgetTracker

PRICED = ModelPricing("gpt-4o", 2.5, 10.0, "2026-01-01", "test fixture")
FULL_ARGS = {
    "live": True,
    "confirm_live": True,
    "model": "gpt-4o",
    "dataset_version": "v1",
    "max_examples": 2,
    "max_cost_usd": 1.0,
    "api_key": "sk-example-not-a-real-key",
}


def _client(transport=None, **kwargs):
    return OpenAIClient(client=transport or FakeOpenAIClient(), model="gpt-4o", **kwargs)


def _runner(transport=None, max_cost_usd=1.0, max_examples=12, pricing=PRICED):
    return LiveRunner(
        client=_client(transport),
        config=LiveConfig(model="gpt-4o", max_examples=max_examples, max_cost_usd=max_cost_usd),
        pricing=pricing,
        budget=BudgetTracker(max_cost_usd=max_cost_usd),
    )


# -- preconditions ------------------------------------------------------


def test_valid_invocation_passes_every_guard():
    assert check_preconditions(**FULL_ARGS) == []


def test_refuses_without_live_flag():
    problems = check_preconditions(**{**FULL_ARGS, "live": False})
    assert any("--live" in problem for problem in problems)


def test_refuses_without_confirmation():
    problems = check_preconditions(**{**FULL_ARGS, "confirm_live": False})
    assert any("--confirm-live" in problem for problem in problems)


def test_refuses_without_an_api_key():
    problems = check_preconditions(**{**FULL_ARGS, "api_key": None})
    assert any("OPENAI_API_KEY" in problem for problem in problems)


def test_refuses_without_a_finite_example_cap():
    assert any(
        "--max-examples" in p for p in check_preconditions(**{**FULL_ARGS, "max_examples": None})
    )
    assert any(
        "--max-examples" in p for p in check_preconditions(**{**FULL_ARGS, "max_examples": 0})
    )


def test_refuses_without_a_finite_budget():
    for value in (None, 0, -1, float("inf"), float("nan")):
        problems = check_preconditions(**{**FULL_ARGS, "max_cost_usd": value})
        assert any("--max-cost-usd" in problem for problem in problems), value


def test_refuses_without_an_explicit_dataset_version():
    problems = check_preconditions(**{**FULL_ARGS, "dataset_version": ""})
    assert any("--dataset-version" in problem for problem in problems)


def test_refuses_without_a_model():
    problems = check_preconditions(**{**FULL_ARGS, "model": "  "})
    assert any("--model" in problem for problem in problems)


def test_every_problem_is_reported_at_once():
    problems = check_preconditions(
        live=False,
        confirm_live=False,
        model="",
        dataset_version="",
        max_examples=None,
        max_cost_usd=None,
        api_key=None,
    )
    assert len(problems) >= 6


def test_dry_run_needs_no_key_and_no_confirmation():
    problems = check_preconditions(
        **{**FULL_ARGS, "api_key": None, "confirm_live": False}, dry_run=True
    )
    assert problems == []


# -- budget planning ----------------------------------------------------


def test_plan_reports_unavailable_cost_without_pricing():
    plan = plan_run(
        LiveConfig(model="gpt-4o", max_examples=5, max_cost_usd=1.0), load_dataset("v1")
    )
    assert plan["cost_estimate_status"] == "unavailable"
    assert plan["worst_case_cost_usd"] is None


def test_plan_bounds_spend_before_any_call(monkeypatch):
    import product_generator.live_benchmark as module

    monkeypatch.setattr(module, "load_pricing", lambda model, path=None: PRICED)
    plan = plan_run(
        LiveConfig(model="gpt-4o", max_examples=10, max_cost_usd=1.0), load_dataset("v1")
    )
    assert plan["worst_case_cost_usd"] == pytest.approx(0.175)
    assert plan["within_budget"] is True
    assert plan["assumed_prompt_tokens_per_request"] == ASSUMED_PROMPT_TOKENS


def test_plan_refuses_when_worst_case_exceeds_the_ceiling(monkeypatch):
    import product_generator.live_benchmark as module

    monkeypatch.setattr(module, "load_pricing", lambda model, path=None: PRICED)
    plan = plan_run(
        LiveConfig(model="gpt-4o", max_examples=10, max_cost_usd=0.01), load_dataset("v1")
    )
    assert plan["within_budget"] is False


def test_run_refuses_to_start_over_budget(monkeypatch, tmp_path):
    import product_generator.live_benchmark as module

    monkeypatch.setattr(module, "load_pricing", lambda model, path=None: PRICED)
    config = LiveConfig(
        model="gpt-4o", max_examples=10, max_cost_usd=0.01, output=tmp_path / "run.jsonl"
    )
    with pytest.raises(LiveBenchmarkError, match="exceeds"):
        run_live_benchmark(config, client=_client())
    assert not (tmp_path / "run.jsonl").exists(), "nothing may be written when a run is refused"


def test_run_without_a_key_or_client_refuses(monkeypatch, tmp_path):
    config = LiveConfig(
        model="gpt-4o", max_examples=1, max_cost_usd=1.0, output=tmp_path / "r.jsonl"
    )
    with pytest.raises(LiveBenchmarkError, match="no API key"):
        run_live_benchmark(config, api_key=None)


# -- execution behaviour ------------------------------------------------


def test_run_stops_before_exceeding_the_budget():
    runner = _runner(max_cost_usd=0.010)
    results = _execute(runner, load_dataset("v1").take(12), runner.budget, 0.0175, 1)
    assert len(results) < 12
    assert runner.budget.spent_usd <= 0.010
    assert runner.budget.stopped_reason


def test_run_fails_closed_when_cost_cannot_be_measured():
    """A success we cannot cost means the next call cannot be proven affordable."""

    class NoUsage(FakeOpenAIClient):
        def _create(self, **kwargs):
            response = super()._create(**kwargs)
            response.usage = None
            return response

    runner = _runner(transport=NoUsage())
    results = _execute(runner, load_dataset("v1").take(12), runner.budget, 0.0175, 1)
    assert len(results) == 1
    assert "cannot be bounded" in runner.budget.stopped_reason


def test_a_single_failure_does_not_abort_the_run():
    class Flaky(FakeOpenAIClient):
        calls = 0

        def _create(self, **kwargs):
            Flaky.calls += 1
            if Flaky.calls == 1:
                raise ValueError("bad request")
            return super()._create(**kwargs)

    runner = _runner(transport=Flaky())
    runner.client.max_retries = 1
    results = _execute(runner, load_dataset("v1").take(3), runner.budget, 0.0175, 1)
    assert [r["status"] for r in results] == ["error", "success", "success"]
    assert results[0]["telemetry"]["error_category"]


def test_results_never_contain_image_payloads_or_keys(tmp_path, monkeypatch):
    import product_generator.live_benchmark as module

    monkeypatch.setattr(module, "load_pricing", lambda model, path=None: PRICED)
    config = LiveConfig(
        model="gpt-4o", max_examples=3, max_cost_usd=1.0, output=tmp_path / "run.jsonl"
    )
    run_live_benchmark(config, client=_client())

    text = (tmp_path / "run.jsonl").read_text()
    assert "base64," not in text
    assert "sk-" not in text
    assert "authorization" not in text.lower()


def test_manifest_records_provenance(tmp_path, monkeypatch):
    import product_generator.live_benchmark as module

    monkeypatch.setattr(module, "load_pricing", lambda model, path=None: PRICED)
    config = LiveConfig(
        model="gpt-4o", max_examples=2, max_cost_usd=1.0, output=tmp_path / "run.jsonl"
    )
    manifest = run_live_benchmark(config, client=_client())["manifest"]

    for field in (
        "run_id",
        "dataset_version",
        "dataset_commit",
        "model",
        "sdk_version",
        "started_at",
        "finished_at",
        "max_examples",
        "examples_attempted",
        "examples_succeeded",
        "examples_failed",
        "random_seed",
        "live",
        "results_file",
    ):
        assert field in manifest, f"manifest is missing {field}"
    assert manifest["live"] is True
    assert manifest["examples_attempted"] == 2

    written = json.loads((tmp_path / "run_manifest.json").read_text())
    assert written["run_id"] == manifest["run_id"]


def test_manifest_never_claims_human_results(tmp_path, monkeypatch):
    import product_generator.live_benchmark as module

    monkeypatch.setattr(module, "load_pricing", lambda model, path=None: PRICED)
    config = LiveConfig(
        model="gpt-4o", max_examples=1, max_cost_usd=1.0, output=tmp_path / "run.jsonl"
    )
    manifest = run_live_benchmark(config, client=_client())["manifest"]
    assert manifest["human_review"]["status"] == "not_measured"


def test_concurrency_is_bounded():
    config = LiveConfig(model="gpt-4o", max_examples=1, max_cost_usd=1.0, concurrency=99)
    dataset = load_dataset("v1")
    plan = plan_run(config, dataset)
    assert plan["planned_requests"] == 1
    runner = _runner()
    results = _execute(runner, dataset.take(4), runner.budget, 0.0175, 99)
    assert len(results) == 4  # bounded internally, never more than MAX_CONCURRENCY at once
    assert MAX_CONCURRENCY <= 4


def test_max_examples_caps_requests(monkeypatch, tmp_path):
    import product_generator.live_benchmark as module

    monkeypatch.setattr(module, "load_pricing", lambda model, path=None: PRICED)
    config = LiveConfig(
        model="gpt-4o", max_examples=2, max_cost_usd=1.0, output=tmp_path / "run.jsonl"
    )
    outcome = run_live_benchmark(config, client=_client())
    assert len(outcome["results"]) == 2


def test_read_api_key_returns_none_without_one(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *args, **kwargs: False)
    assert read_api_key() is None


# -- CLI surface --------------------------------------------------------


def test_cli_refuses_live_without_confirmation(capsys, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    code = evaluate_main(
        ["--live", "--model", "gpt-4o", "--max-examples", "2", "--max-cost-usd", "1"]
    )
    assert code == 3
    assert "--confirm-live" in capsys.readouterr().err


def test_cli_refuses_live_without_budget(capsys, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    code = evaluate_main(["--live", "--confirm-live", "--model", "gpt-4o", "--max-examples", "2"])
    assert code == 3
    assert "--max-cost-usd" in capsys.readouterr().err


def test_cli_dry_run_makes_no_call_and_needs_no_key(capsys, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *args, **kwargs: False)
    code = evaluate_main(
        [
            "--live",
            "--dry-run",
            "--model",
            "gpt-4o",
            "--max-examples",
            "10",
            "--max-cost-usd",
            "2.00",
        ]
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "DRY RUN" in output
    assert "no request was sent" in output


def test_default_evaluation_still_works(tmp_path, capsys):
    """The pre-existing offline command must be untouched by all of this."""
    code = evaluate_main(["--report", str(tmp_path / "report.json")])
    assert code == 0
    assert "Deterministic evaluation" in capsys.readouterr().out


def test_bad_input_is_recorded_as_a_failure_not_a_crash():
    """A fixture that cannot be prepared must not abort the run."""

    class Broken:
        fixture_id = "broken_001"
        edge_case = None
        product_metadata = {"masterCategory": "Apparel"}

        def to_product(self):
            raise ValueError("image spec is unusable")

    runner = _runner()
    result = runner.run_fixture(Broken())
    assert result["status"] == "error"
    assert result["telemetry"]["error_category"] == "input_preparation"
    assert result["telemetry"]["latency_ms"] is not None


def test_an_unparseable_response_is_recorded_as_invalid():
    class Garbage(FakeOpenAIClient):
        def _create(self, **kwargs):
            response = super()._create(**kwargs)
            response.choices[0].message.content = "not json at all"
            return response

    runner = _runner(transport=Garbage())
    result = runner.run_fixture(load_dataset("v1").get("shirt_001"))
    assert result["status"] == "error"
    assert result["telemetry"]["error_category"] == "invalid_response"
    # Usage is still captured for a call that was billed but produced junk.
    assert result["telemetry"]["usage_available"] is True


def test_error_categories_are_counted_in_the_manifest(tmp_path, monkeypatch):
    import product_generator.live_benchmark as module

    monkeypatch.setattr(module, "load_pricing", lambda model, path=None: PRICED)

    class AlwaysBad(FakeOpenAIClient):
        def _create(self, **kwargs):
            raise ValueError("nope")

    config = LiveConfig(
        model="gpt-4o", max_examples=2, max_cost_usd=1.0, output=tmp_path / "run.jsonl"
    )
    manifest = run_live_benchmark(config, client=_client(AlwaysBad(), max_retries=1))["manifest"]

    assert manifest["examples_failed"] == 2
    assert manifest["failure_rate"] == 1.0
    assert sum(manifest["error_categories"].values()) == 2
    assert manifest["latency"]["sample_count"] == 0


def test_concurrent_batches_respect_the_budget():
    """With workers > 1 a batch is only taken if the budget covers all of it."""
    runner = _runner(max_cost_usd=0.05)
    results = _execute(runner, load_dataset("v1").take(12), runner.budget, 0.0175, 4)
    assert runner.budget.spent_usd <= 0.05
    assert len(results) < 12


def test_concurrent_execution_without_a_priced_ceiling():
    runner = _runner(pricing=ModelPricing("gpt-4o", None, None, None, "unavailable"))
    results = _execute(runner, load_dataset("v1").take(4), runner.budget, None, 2)
    # Fails closed on the first unmeasurable success.
    assert len(results) <= 4
    assert runner.budget.stopped_reason


def test_sdk_version_is_reported():
    from product_generator.live_benchmark import _sdk_version

    assert isinstance(_sdk_version(), str)
