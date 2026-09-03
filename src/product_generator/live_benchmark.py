"""The gated live benchmark.

This is the only code path in the project that may spend money, so every
guard is explicit and every one of them fails closed:

* Two independent flags (``--live`` and ``--confirm-live``) must both be given.
  One flag is easy to leave in a shell history; two is a decision.
* A key must come from the environment. It is never read from an argument, so
  it cannot land in a process listing or a shell history.
* Finite ``--max-examples`` and ``--max-cost-usd`` are mandatory.
* The worst-case spend is computed *before the first request* and the run is
  refused if it exceeds the ceiling.
* If usage cannot be measured, cost cannot be bounded, so the run stops. An
  unmeasurable spend is treated as an unacceptable one.

Results carry counts, timings and identifiers only -- never image payloads,
prompts or credentials.
"""

from __future__ import annotations

import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .claims import empty_field_count, extract_claim_candidates, metadata_consistency
from .fixtures import Dataset, Fixture, dataset_commit, load_dataset
from .logging_utils import get_logger
from .openai_client import DEFAULT_MAX_TOKENS, DEFAULT_MODEL, OpenAIClient, extract_usage
from .parsing import ParseError, encode_image, parse_listing
from .pricing import ModelPricing, load_pricing, worst_case_cost_usd
from .prompts import build_messages, build_product_prompt
from .quality import quality_report
from .telemetry import (
    BudgetTracker,
    CallTelemetry,
    extract_response_id,
    summarize_latency,
    utc_now_iso,
)

logger = get_logger()

RUNS_DIR = Path("evaluation/runs")

#: Pessimistic prompt-token allowance per request, used only to bound the
#: worst case before any call is made. A vision request is image-dominated;
#: this is set high on purpose so the estimate over-states rather than under.
ASSUMED_PROMPT_TOKENS = 3000

#: Concurrency ceiling. Bounded so a benchmark cannot become a load test.
MAX_CONCURRENCY = 4


class LiveBenchmarkError(RuntimeError):
    """Raised when a live run is refused. The message says which guard fired."""


@dataclass(frozen=True)
class LiveConfig:
    """A validated request to run the live benchmark."""

    model: str = DEFAULT_MODEL
    dataset_version: str = "v1"
    max_examples: int = 1
    max_cost_usd: float = 0.10
    max_tokens: int = DEFAULT_MAX_TOKENS
    concurrency: int = 1
    random_seed: int | None = None
    dry_run: bool = False
    output: Path = RUNS_DIR / "live_run.jsonl"


def check_preconditions(
    live: bool,
    confirm_live: bool,
    model: str | None,
    dataset_version: str | None,
    max_examples: int | None,
    max_cost_usd: float | None,
    api_key: str | None,
    dry_run: bool = False,
) -> list[str]:
    """Return every reason this run must not proceed.

    All reasons are collected rather than raising on the first, so an operator
    fixes one invocation instead of discovering the guards one at a time.
    """
    problems: list[str] = []

    if not live:
        problems.append("--live is required to make real API calls")
    if not confirm_live and not dry_run:
        problems.append("--confirm-live is required: it is the explicit spend confirmation")
    if not model or not str(model).strip():
        problems.append("--model is required and must name a model available to your account")
    if not dataset_version or not str(dataset_version).strip():
        problems.append("--dataset-version is required so a run can be reproduced")

    if max_examples is None:
        problems.append("--max-examples is required and must be finite")
    elif max_examples < 1:
        problems.append("--max-examples must be at least 1")

    if max_cost_usd is None:
        problems.append("--max-cost-usd is required and must be finite")
    elif not _is_finite(max_cost_usd) or max_cost_usd <= 0:
        problems.append("--max-cost-usd must be a finite number greater than 0")

    # A dry run must not need a credential: proving the guards work should never
    # require holding a key.
    if not dry_run and not api_key:
        problems.append(
            "OPENAI_API_KEY is not set in the environment. "
            "The key is read from the environment only, never from an argument."
        )

    return problems


def _is_finite(value: float) -> bool:
    return value == value and value not in (float("inf"), float("-inf"))


def plan_run(config: LiveConfig, dataset: Dataset) -> dict[str, Any]:
    """Estimate the worst case before anything is sent.

    Returns the plan and whether it is within budget. A plan whose cost cannot
    be estimated is *allowed to proceed only under the per-call stop rule*: the
    run will halt the moment a call comes back without usable usage data.
    """
    pricing = load_pricing(config.model)
    planned = min(config.max_examples, len(dataset))
    worst_case = worst_case_cost_usd(pricing, planned, config.max_tokens, ASSUMED_PROMPT_TOKENS)

    within_budget = worst_case is None or worst_case <= config.max_cost_usd

    return {
        "model": config.model,
        "dataset_version": dataset.version,
        "dataset_size": len(dataset),
        "max_examples": config.max_examples,
        "planned_requests": planned,
        "max_requests_including_retries": planned,
        "max_tokens_per_request": config.max_tokens,
        "assumed_prompt_tokens_per_request": ASSUMED_PROMPT_TOKENS,
        "pricing": pricing.to_dict(),
        "worst_case_cost_usd": worst_case,
        "max_cost_usd": config.max_cost_usd,
        "within_budget": within_budget,
        "cost_estimate_status": ("estimated" if worst_case is not None else "unavailable"),
        "note": (
            "Worst case assumes every request uses the full completion budget. "
            + (
                "No pricing is configured for this model, so spend cannot be "
                "estimated in advance; the run will stop at the first call whose "
                "cost cannot be measured."
                if worst_case is None
                else "The run stops before this ceiling is crossed."
            )
        ),
    }


@dataclass
class LiveRunner:
    """Executes the benchmark against a live transport."""

    client: OpenAIClient
    config: LiveConfig
    pricing: ModelPricing
    budget: BudgetTracker
    results: list[dict[str, Any]] = field(default_factory=list)

    def run_fixture(self, fixture: Fixture) -> dict[str, Any]:
        """Generate one listing and record safe telemetry for it.

        Never raises: a failure becomes a recorded result so the run continues.
        """
        telemetry = CallTelemetry(fixture_id=fixture.fixture_id, model=self.config.model)
        telemetry.started_at = utc_now_iso()
        started = _monotonic()

        try:
            product = fixture.to_product()
            encoded = encode_image(product.image)
            messages = build_messages(encoded, build_product_prompt(product))
        except (ParseError, ValueError) as error:
            telemetry.status = "error"
            telemetry.error_category = "input_preparation"
            telemetry.finished_at = utc_now_iso()
            telemetry.latency_ms = round((_monotonic() - started) * 1000, 1)
            return self._result(fixture, telemetry, listing=None, error=str(error))

        api_result = self.client.create_chat_completion(messages, model=self.config.model)

        telemetry.finished_at = utc_now_iso()
        telemetry.latency_ms = round((_monotonic() - started) * 1000, 1)
        telemetry.attempts = api_result.attempts
        telemetry.retries = max(0, api_result.attempts - 1)
        telemetry.response_id = extract_response_id(api_result.response)
        telemetry.record_usage(extract_usage(api_result.response), self.pricing)

        if not api_result.succeeded:
            telemetry.status = "error"
            telemetry.error_category = (
                api_result.error_category.value if api_result.error_category else "unknown"
            )
            return self._result(fixture, telemetry, listing=None, error=api_result.error)

        try:
            listing = parse_listing(api_result.response)
        except ParseError as error:
            telemetry.status = "error"
            telemetry.error_category = "invalid_response"
            return self._result(fixture, telemetry, listing=None, error=str(error))

        telemetry.status = "success"
        return self._result(fixture, telemetry, listing=listing.model_dump(), error=None)

    def _result(
        self,
        fixture: Fixture,
        telemetry: CallTelemetry,
        listing: dict[str, Any] | None,
        error: str | None,
    ) -> dict[str, Any]:
        """Assemble one result row. Contains no image data and no credentials."""
        listing_id = f"{fixture.fixture_id}::{telemetry.response_id or uuid.uuid4().hex[:8]}"
        result: dict[str, Any] = {
            "fixture_id": fixture.fixture_id,
            "listing_id": listing_id,
            "edge_case": fixture.edge_case,
            "category": fixture.product_metadata.get("masterCategory"),
            "telemetry": telemetry.to_dict(),
            "status": telemetry.status,
            "error": _truncate(error) if error else None,
        }

        if listing is not None:
            result["listing"] = listing
            result["quality"] = quality_report(listing)
            result["quality"]["empty_field_count"] = empty_field_count(listing)
            result["metadata_consistency"] = metadata_consistency(listing, fixture.product_metadata)
            result["claim_candidates"] = extract_claim_candidates(
                listing, fixture.fixture_id, listing_id
            )
        return result


def _monotonic() -> float:
    import time

    return time.monotonic()


def _truncate(text: str, limit: int = 300) -> str:
    """Bound an error message so a provider payload cannot bloat a result file."""
    text = str(text)
    return text if len(text) <= limit else text[:limit] + "...[truncated]"


def run_live_benchmark(
    config: LiveConfig,
    api_key: str | None = None,
    client: OpenAIClient | None = None,
    dataset: Dataset | None = None,
) -> dict[str, Any]:
    """Execute the benchmark and write a manifest plus a JSONL result file.

    ``client`` is injectable so the whole flow is testable without a network.
    """
    dataset = dataset or load_dataset(config.dataset_version)
    pricing = load_pricing(config.model)
    budget = BudgetTracker(max_cost_usd=config.max_cost_usd)

    plan = plan_run(config, dataset)
    if not plan["within_budget"]:
        raise LiveBenchmarkError(
            f"refusing to start: worst-case spend ${plan['worst_case_cost_usd']} "
            f"exceeds --max-cost-usd ${config.max_cost_usd}"
        )

    if client is None:
        if not api_key:
            raise LiveBenchmarkError("no API key available; refusing to start a live run")
        from .openai_client import build_openai_client

        client = build_openai_client(
            api_key=api_key, model=config.model, max_tokens=config.max_tokens
        )

    run_id = f"run_{utc_now_iso().replace(':', '').replace('-', '')[:15]}_{uuid.uuid4().hex[:6]}"
    started_at = utc_now_iso()

    selected = dataset.take(config.max_examples)
    runner = LiveRunner(client=client, config=config, pricing=pricing, budget=budget)

    per_call_ceiling = (
        pricing.cost_usd(
            {"prompt_tokens": ASSUMED_PROMPT_TOKENS, "completion_tokens": config.max_tokens}
        )
        if pricing.available
        else None
    )

    results = _execute(runner, selected, budget, per_call_ceiling, config.concurrency)

    finished_at = utc_now_iso()
    succeeded = [r for r in results if r["status"] == "success"]
    failed = [r for r in results if r["status"] != "success"]

    manifest = _build_manifest(
        run_id=run_id,
        config=config,
        dataset=dataset,
        plan=plan,
        budget=budget,
        results=results,
        succeeded=succeeded,
        failed=failed,
        started_at=started_at,
        finished_at=finished_at,
    )

    _write_run(config.output, manifest, results)
    return {"manifest": manifest, "results": results}


def _execute(
    runner: LiveRunner,
    fixtures: tuple[Fixture, ...],
    budget: BudgetTracker,
    per_call_ceiling: float | None,
    concurrency: int,
) -> list[dict[str, Any]]:
    """Run fixtures in deterministic order, stopping the moment budget is at risk."""
    results: list[dict[str, Any]] = []
    workers = max(1, min(int(concurrency), MAX_CONCURRENCY))

    def process(batch: tuple[Fixture, ...]) -> list[dict[str, Any]]:
        if workers == 1:
            return [runner.run_fixture(fixture) for fixture in batch]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(runner.run_fixture, batch))

    index = 0
    while index < len(fixtures):
        if not budget.can_afford(per_call_ceiling):
            budget.stop("stopped before the next request would risk exceeding --max-cost-usd")
            logger.warning("budget stop: %s", budget.stopped_reason)
            break

        # With concurrency > 1, only take a batch the budget can cover in full.
        batch_size = 1
        if workers > 1 and per_call_ceiling:
            affordable = int(budget.remaining_usd // per_call_ceiling)
            batch_size = max(1, min(workers, affordable, len(fixtures) - index))
        elif workers > 1:
            batch_size = min(workers, len(fixtures) - index)

        batch = fixtures[index : index + batch_size]
        batch_results = process(batch)

        for result in batch_results:
            results.append(result)
            telemetry = result["telemetry"]
            budget.charge(_as_telemetry(telemetry))

            # Fail closed: a successful call we cannot cost means we cannot
            # prove the next one is affordable either.
            if result["status"] == "success" and telemetry["estimated_cost_usd"] is None:
                budget.stop(
                    "stopped: a successful call returned no measurable cost "
                    f"({telemetry['cost_status']}), so spend cannot be bounded"
                )

        index += len(batch)

        if budget.stopped_reason:
            logger.warning("run halted: %s", budget.stopped_reason)
            break
        if budget.exceeded():
            budget.stop("stopped: configured budget reached")
            break

    return results


def _as_telemetry(data: dict[str, Any]) -> CallTelemetry:
    telemetry = CallTelemetry(fixture_id=data["fixture_id"], model=data["model"])
    telemetry.estimated_cost_usd = data.get("estimated_cost_usd")
    return telemetry


def _build_manifest(
    run_id: str,
    config: LiveConfig,
    dataset: Dataset,
    plan: dict[str, Any],
    budget: BudgetTracker,
    results: list[dict[str, Any]],
    succeeded: list[dict[str, Any]],
    failed: list[dict[str, Any]],
    started_at: str,
    finished_at: str,
) -> dict[str, Any]:
    latencies = [
        r["telemetry"]["latency_ms"] for r in succeeded if r["telemetry"]["latency_ms"] is not None
    ]
    usage_rows = [r["telemetry"] for r in results if r["telemetry"]["usage_available"]]

    error_categories: dict[str, int] = {}
    for result in failed:
        key = str(result["telemetry"].get("error_category") or "unknown")
        error_categories[key] = error_categories.get(key, 0) + 1

    return {
        "run_id": run_id,
        "dataset_version": dataset.version,
        "dataset_commit": dataset_commit(dataset.path),
        "dataset_license": dataset.license,
        "model": config.model,
        "sdk_version": _sdk_version(),
        "package_version": _package_version(),
        "started_at": started_at,
        "finished_at": finished_at,
        "max_examples": config.max_examples,
        "examples_attempted": len(results),
        "examples_succeeded": len(succeeded),
        "examples_failed": len(failed),
        "random_seed": config.random_seed,
        "fixture_order": "dataset file order (deterministic)",
        "concurrency": max(1, min(config.concurrency, MAX_CONCURRENCY)),
        "live": True,
        "results_file": str(config.output),
        "budget": budget.to_dict(),
        "pricing": plan["pricing"],
        "planned_worst_case_cost_usd": plan["worst_case_cost_usd"],
        "usage": {
            "calls_with_usage": len(usage_rows),
            "total_prompt_tokens": _total(usage_rows, "prompt_tokens"),
            "total_completion_tokens": _total(usage_rows, "completion_tokens"),
            "total_tokens": _total(usage_rows, "total_tokens"),
            "status": "measured" if usage_rows else "unavailable",
        },
        "latency": summarize_latency(latencies),
        "retries": {
            "total_retries": sum(r["telemetry"]["retries"] for r in results),
            "calls_with_retry": sum(1 for r in results if r["telemetry"]["retries"] > 0),
        },
        "failure_rate": (round(len(failed) / len(results), 4) if results else None),
        "error_categories": error_categories,
        "quality": {
            "deterministic_pass": sum(
                1 for r in succeeded if r.get("quality", {}).get("quality_checks_passed")
            ),
            "listings": len(succeeded),
            "note": (
                "Deterministic checks only. Visual accuracy and hallucination "
                "rate require human review; see docs/human_review_rubric.md."
            ),
        },
        "human_review": {
            "status": "not_measured",
            "note": "No human review is recorded by a benchmark run. Run `python -m product_generator.review`.",
        },
    }


def _total(rows: list[dict[str, Any]], field_name: str) -> int | None:
    values = [row[field_name] for row in rows if row.get(field_name) is not None]
    return sum(values) if values else None


def _sdk_version() -> str:
    try:
        import openai

        return str(openai.__version__)
    except Exception:  # noqa: BLE001 - version reporting must never break a run
        return "unavailable"


def _package_version() -> str:
    from . import __version__

    return __version__


def _write_run(output: Path | str, manifest: dict[str, Any], results: list[dict[str, Any]]) -> Path:
    """Write results as JSONL and the manifest alongside them."""
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for result in results:
            handle.write(json.dumps(result) + "\n")

    manifest_path = path.with_name(path.stem + "_manifest.json")
    manifest_path.write_text(json.dumps(manifest, indent=2))
    logger.info("wrote %s result(s) to %s", len(results), path)
    return path


def read_api_key() -> str | None:
    """Read the key from the environment only, loading ``.env`` if present."""
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:  # pragma: no cover - python-dotenv is a dependency
        pass
    key = os.getenv("OPENAI_API_KEY")
    return key.strip() or None if key else None
