"""Deterministic offline evaluation of listing quality and run behaviour.

Three tiers are kept strictly separate, because they carry very different
epistemic weight:

1. **Deterministic checks** -- computed in Python, fully reproducible. These
   are the only numbers this project reports as measured facts.
2. **Human-review dimensions** -- visual accuracy, hallucinated attributes and
   the like. These *cannot* be computed. This module emits a blank review
   template and explicitly records that no labelled dataset exists.
3. **Operational metrics** -- success rate, retry rate, latency, tokens, cost.
   Under ``--mock`` these describe the fake transport, not the live API, and
   are labelled as such in the report.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .data import SAMPLE_PRODUCTS
from .logging_utils import configure_logging
from .openai_client import DEFAULT_MAX_TOKENS, DEFAULT_MODEL
from .pipeline import PipelineConfig, run_pipeline
from .quality import aggregate_quality

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_BAD_CONFIG = 2
#: A live run that was refused by a safety guard. Distinct from a failed run.
EXIT_REFUSED = 3

# Dimensions a human reviewer must judge; no automated proxy is claimed.
HUMAN_REVIEW_DIMENSIONS = (
    "visual_accuracy",
    "hallucinated_attributes",
    "description_usefulness",
    "seo_relevance",
    "brand_style_appropriateness",
)

NO_LABELLED_DATASET_NOTE = (
    "No human-labelled dataset exists for this project. The human-review "
    "dimensions below are an unfilled template, not results. Any score for "
    "them must be produced by a human reviewer."
)


def build_review_template(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Emit a blank per-listing review sheet for manual labelling."""
    template = []
    for record in records:
        if record["status"] != "success":
            continue
        template.append(
            {
                "id": record["id"],
                "product_name": record["product_name"],
                "title": record["listing"]["title"],
                "scores": dict.fromkeys(HUMAN_REVIEW_DIMENSIONS),
                "scale": "1-5, or null if not yet reviewed",
                "reviewer": None,
                "notes": None,
            }
        )
    return template


def evaluate(
    input_path: Path | str = SAMPLE_PRODUCTS,
    num_products: int = 3,
    output_path: Path | str = "outputs/evaluation_run.json",
) -> dict[str, Any]:
    """Run the fixture set through the pipeline offline and score the output."""
    config = PipelineConfig(
        num_products=num_products,
        request_delay=0.0,
        output_path=Path(output_path),
        mock=True,
    )
    result = run_pipeline(config=config, input_path=input_path)

    quality_reports = [
        record["quality"] for record in result.records if record["status"] == "success"
    ]

    return {
        "mode": "mock",
        "dataset": str(input_path),
        "dataset_kind": "local deterministic fixture",
        "products_evaluated": len(result.records),
        "caveat": (
            "Mock mode uses a deterministic fake client. Operational metrics "
            "below describe this offline harness and are NOT live API "
            "performance. Deterministic quality checks are fully valid: they "
            "test that the validation layer accepts conforming output and "
            "computes the derived values correctly."
        ),
        "deterministic_quality": {
            "per_listing": quality_reports,
            "aggregate": aggregate_quality(quality_reports),
        },
        "operational": {
            "success_rate": result.summary["success_rate"],
            "retry_rate": result.summary["retry_rate"],
            "total_attempts": result.summary["total_attempts"],
            "mean_latency_seconds": result.summary["mean_latency_seconds"],
            "total_tokens": result.summary["total_tokens"],
            "total_estimated_cost_usd": result.summary["total_estimated_cost_usd"],
            "error_categories": result.summary["error_categories"],
            "note": (
                "Latency reflects local fake-client execution. Token counts and "
                "cost are synthetic fixture values used to exercise the cost "
                "estimation path, not billing data."
            ),
        },
        "human_review": {
            "labelled_dataset_available": False,
            "note": NO_LABELLED_DATASET_NOTE,
            "dimensions": list(HUMAN_REVIEW_DIMENSIONS),
            "template": build_review_template(result.records),
        },
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="product-generator-evaluate",
        description=(
            "Evaluate listing quality. The default is a deterministic offline run "
            "that makes no network calls and needs no API key. Live benchmarking "
            "is opt-in and requires two explicit flags plus a spend ceiling."
        ),
    )
    # Offline evaluation (the default, unchanged).
    parser.add_argument("--input", type=Path, default=SAMPLE_PRODUCTS)
    parser.add_argument("--num-products", type=int, default=3)
    parser.add_argument("--report", type=Path, default=Path("outputs/evaluation_report.json"))
    parser.add_argument("--log-level", default="WARNING")

    live = parser.add_argument_group(
        "live benchmark (spends real money; every flag below is required)"
    )
    live.add_argument(
        "--live",
        action="store_true",
        help="Benchmark against the real API. Requires --confirm-live.",
    )
    live.add_argument(
        "--confirm-live",
        action="store_true",
        help="Explicit confirmation that this run may spend money.",
    )
    live.add_argument(
        "--dry-run",
        action="store_true",
        help="Estimate requests and worst-case spend without calling the API.",
    )
    live.add_argument("--model", default=DEFAULT_MODEL, help="Model id (default: %(default)s).")
    live.add_argument("--dataset-version", default="v1", help="Fixture dataset version.")
    live.add_argument("--max-examples", type=int, default=None, help="Hard cap on requests.")
    live.add_argument("--max-cost-usd", type=float, default=None, help="Hard spend ceiling in USD.")
    live.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    live.add_argument("--concurrency", type=int, default=1, help="Bounded parallel requests.")
    live.add_argument(
        "--output",
        type=Path,
        default=Path("evaluation/runs/live_run.jsonl"),
        help="Where run results are written (gitignored).",
    )

    export = parser.add_argument_group("sanitized export")
    export.add_argument(
        "--export-run",
        type=Path,
        default=None,
        help="Export a run's results as a sanitized, publishable summary.",
    )
    export.add_argument("--export-to", type=Path, default=None, help="Path for the export.")
    return parser


def _run_live(args: argparse.Namespace) -> int:
    """Handle --live, including the dry run. Returns a process exit code."""
    from .fixtures import DatasetError, load_dataset
    from .live_benchmark import (
        LiveBenchmarkError,
        LiveConfig,
        check_preconditions,
        plan_run,
        read_api_key,
        run_live_benchmark,
    )

    api_key = read_api_key()
    problems = check_preconditions(
        live=args.live,
        confirm_live=args.confirm_live,
        model=args.model,
        dataset_version=args.dataset_version,
        max_examples=args.max_examples,
        max_cost_usd=args.max_cost_usd,
        api_key=api_key,
        dry_run=args.dry_run,
    )
    if problems:
        print("error: refusing to run the live benchmark:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return EXIT_REFUSED

    config = LiveConfig(
        model=args.model,
        dataset_version=args.dataset_version,
        max_examples=args.max_examples,
        max_cost_usd=args.max_cost_usd,
        max_tokens=args.max_tokens,
        concurrency=args.concurrency,
        dry_run=args.dry_run,
        output=args.output,
    )

    try:
        dataset = load_dataset(config.dataset_version)
    except DatasetError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_REFUSED

    plan = plan_run(config, dataset)

    if args.dry_run:
        _print_plan(plan, live=False)
        print("\nDRY RUN: no request was sent and no API key was required.")
        return EXIT_OK if plan["within_budget"] else EXIT_REFUSED

    if not plan["within_budget"]:
        print(
            f"error: worst-case spend ${plan['worst_case_cost_usd']} exceeds "
            f"--max-cost-usd ${config.max_cost_usd}",
            file=sys.stderr,
        )
        return EXIT_REFUSED

    _print_plan(plan, live=True)
    try:
        outcome = run_live_benchmark(config, api_key=api_key)
    except LiveBenchmarkError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_REFUSED

    _print_live_summary(outcome["manifest"])
    return EXIT_OK if outcome["manifest"]["examples_failed"] == 0 else EXIT_FAILED


def _print_plan(plan: dict[str, Any], live: bool) -> None:
    print("Live benchmark plan")
    print("-" * 56)
    print(f"Model              : {plan['model']}")
    print(f"Dataset            : {plan['dataset_version']} ({plan['dataset_size']} fixtures)")
    print(f"Planned requests   : {plan['planned_requests']} (max {plan['max_examples']})")
    print(f"Max tokens/request : {plan['max_tokens_per_request']}")
    pricing = plan["pricing"]
    if pricing["cost_estimation_available"]:
        print(
            f"Pricing            : in ${pricing['input_usd_per_1m_tokens']}/1M, "
            f"out ${pricing['output_usd_per_1m_tokens']}/1M "
            f"(effective {pricing['effective_date']})"
        )
        print(f"Worst-case spend   : ${plan['worst_case_cost_usd']}")
    else:
        print(f"Pricing            : unavailable - {pricing['source']}")
        print("Worst-case spend   : unavailable (cannot be estimated in advance)")
    print(f"Budget ceiling     : ${plan['max_cost_usd']}")
    print(f"Within budget      : {plan['within_budget']}")
    print("-" * 56)
    print(plan["note"])
    if live:
        print("\nLIVE MODE: real requests will now be sent and real money may be spent.")


def _print_live_summary(manifest: dict[str, Any]) -> None:
    print("\n" + "=" * 56)
    print(f"Run id           : {manifest['run_id']}")
    print(f"Model / SDK      : {manifest['model']} / openai {manifest['sdk_version']}")
    print(f"Dataset          : {manifest['dataset_version']} @ {manifest['dataset_commit'][:12]}")
    print(
        f"Examples         : {manifest['examples_succeeded']} ok, "
        f"{manifest['examples_failed']} failed of {manifest['examples_attempted']}"
    )
    usage = manifest["usage"]
    print(
        f"Tokens           : {usage['total_tokens'] if usage['total_tokens'] is not None else 'unavailable'}"
    )
    budget = manifest["budget"]
    print(
        "Estimated cost   : "
        + (f"${budget['spent_usd']}" if budget["cost_status"] != "unavailable" else "unavailable")
        + f" of ${budget['max_cost_usd']} ceiling"
    )
    latency = manifest["latency"]
    print(
        f"Latency          : median {latency['median_ms']}ms, "
        f"p95 {latency['p95_ms'] if latency['p95_ms'] is not None else latency['p95_status']}, "
        f"n={latency['sample_count']}"
    )
    print(f"Retries          : {manifest['retries']['total_retries']}")
    print(f"Results          : {manifest['results_file']}")
    if budget["stopped_reason"]:
        print(f"Stopped early    : {budget['stopped_reason']}")
    print("=" * 56)
    print(
        "Deterministic checks only. Visual accuracy and hallucination rate are "
        "NOT measured by this run -- they require human review."
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    configure_logging(args.log_level)

    if args.export_run is not None:
        return _run_export(args)

    if args.live or args.dry_run:
        return _run_live(args)

    if args.num_products < 1:
        print("error: --num-products must be at least 1", file=sys.stderr)
        return EXIT_BAD_CONFIG
    if not Path(args.input).is_file():
        print(f"error: --input file not found: {args.input}", file=sys.stderr)
        return EXIT_BAD_CONFIG

    report = evaluate(input_path=args.input, num_products=args.num_products)

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2))

    aggregate = report["deterministic_quality"]["aggregate"]
    print("Deterministic evaluation (offline, fixture dataset)")
    print("-" * 56)
    print(f"Dataset            : {report['dataset']} ({report['dataset_kind']})")
    print(f"Listings evaluated : {aggregate['listings']}")
    print(f"Quality passed     : {aggregate['passed']}/{aggregate['listings']}")
    print(f"Pass rate          : {aggregate['pass_rate']}")
    print(f"Mean description   : {aggregate['mean_description_word_count']} words")
    print(f"Mean features      : {aggregate['mean_feature_count']}")
    print(f"Mean keywords      : {aggregate['mean_keyword_count']}")
    print("Human-labelled set : not available (template written to report)")
    print(f"Report             : {args.report}")
    print("-" * 56)
    print(report["caveat"])

    return EXIT_OK if aggregate["passed"] == aggregate["listings"] else EXIT_FAILED


def _run_export(args: argparse.Namespace) -> int:
    """Export a run as a sanitized, publishable summary."""
    from .export import SanitizeError, export_run

    destination = args.export_to or Path("docs/proof_artifacts/live_run_summary.json")
    try:
        written = export_run(args.export_run, destination)
    except (SanitizeError, FileNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_BAD_CONFIG
    print(f"Sanitized export written to {written}")
    return EXIT_OK


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
