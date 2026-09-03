"""Command-line interface. Console presentation lives here and nowhere else."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import __version__
from .logging_utils import configure_logging
from .models import DEFAULT_PRICE, ProductData
from .openai_client import (
    DEFAULT_MAX_RETRIES,
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    DEFAULT_TIMEOUT,
)
from .pipeline import PipelineConfig, run_pipeline

EXIT_OK = 0
EXIT_FAILED_PRODUCTS = 1
EXIT_BAD_CONFIG = 2
EXIT_RUNTIME_ERROR = 3

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="product_generator",
        description=(
            "Generate validated e-commerce listings from product images and catalogue metadata."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Run fully offline with a deterministic fake client. No API key needed.",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Local JSON product fixture. Defaults to the HuggingFace dataset "
        "in live mode and to fixtures/sample_products.json in mock mode.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("outputs/product_listings.json"),
        help="Where to write batch results (default: %(default)s).",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Model id (default: %(default)s).")
    parser.add_argument(
        "--num-products", type=int, default=3, help="Products to process (default: %(default)s)."
    )
    parser.add_argument(
        "--price", type=float, default=DEFAULT_PRICE, help="Price override (default: %(default)s)."
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=DEFAULT_MAX_TOKENS,
        help="Max completion tokens (default: %(default)s).",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=DEFAULT_MAX_RETRIES,
        help="Attempts per request (default: %(default)s).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help="Per-request timeout in seconds (default: %(default)s).",
    )
    parser.add_argument(
        "--request-delay",
        type=float,
        default=2.0,
        help="Seconds between requests (default: %(default)s).",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=LOG_LEVELS,
        help="Logging verbosity (default: %(default)s).",
    )
    parser.add_argument("--log-file", type=Path, default=None, help="Optional log file path.")
    parser.add_argument("--quiet", action="store_true", help="Suppress per-product console output.")
    return parser


def validate_args(args: argparse.Namespace) -> list[str]:
    """Return human-readable reasons the configuration is invalid."""
    errors: list[str] = []
    if args.num_products < 1:
        errors.append("--num-products must be at least 1")
    if args.price <= 0:
        errors.append("--price must be greater than 0")
    if args.max_retries < 1:
        errors.append("--max-retries must be at least 1")
    if args.timeout <= 0:
        errors.append("--timeout must be greater than 0")
    if args.request_delay < 0:
        errors.append("--request-delay must not be negative")
    if args.max_tokens < 1:
        errors.append("--max-tokens must be at least 1")
    if not str(args.model).strip():
        errors.append("--model must not be empty")
    if args.input is not None and not Path(args.input).is_file():
        errors.append(f"--input file not found: {args.input}")
    return errors


def _print_start(index: int, total: int, product: ProductData) -> None:
    print(f"\n[{index + 1}/{total}] Processing: {product.product_name}")


def _print_result(_index: int, _total: int, _product: ProductData, record: dict[str, Any]) -> None:
    if record["status"] == "success":
        quality = record["quality"]
        flag = "PASS" if quality["quality_checks_passed"] else "CHECK"
        print(
            f"  ok   [{flag}] title={quality['title_length']}ch "
            f"desc={quality['description_word_count']}w "
            f"features={quality['feature_count']} "
            f"keywords={quality['keyword_count']}"
        )
    else:
        print(f"  fail [{record.get('error_category')}] {record['error']}")


def _print_summary(summary: dict[str, Any], output_path: Path) -> None:
    print("\n" + "=" * 56)
    print(f"Processed        : {summary['processed']}")
    print(f"Successful       : {summary['successful']}")
    print(f"Failed           : {summary['failed']}")
    print(f"Success rate     : {_fmt_rate(summary['success_rate'])}")
    print(f"Retry rate       : {_fmt_rate(summary['retry_rate'])}")
    print(f"Mean latency     : {_fmt(summary['mean_latency_seconds'], 's')}")
    print(
        f"Total tokens     : {summary['total_tokens'] if summary['total_tokens'] is not None else 'unavailable'}"
    )
    cost = summary["total_estimated_cost_usd"]
    print(f"Estimated cost   : {f'${cost:.6f}' if cost is not None else 'unavailable'}")
    quality = summary["quality"]
    print(f"Quality passed   : {quality['passed']}/{quality['listings']}")
    print(f"Results saved to : {output_path}")
    print("=" * 56)


def _fmt_rate(value: float | None) -> str:
    return f"{value * 100:.1f}%" if value is not None else "unavailable"


def _fmt(value: float | None, unit: str) -> str:
    return f"{value:.3f}{unit}" if value is not None else "unavailable"


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    errors = validate_args(args)
    if errors:
        for message in errors:
            print(f"error: {message}", file=sys.stderr)
        return EXIT_BAD_CONFIG

    configure_logging(args.log_level, args.log_file)

    config = PipelineConfig(
        model=args.model,
        num_products=args.num_products,
        price=args.price,
        max_tokens=args.max_tokens,
        max_retries=args.max_retries,
        timeout=args.timeout,
        request_delay=0.0 if args.mock else args.request_delay,
        output_path=args.output,
        mock=args.mock,
    )

    api_key: str | None = None
    if not args.mock:
        try:
            from dotenv import load_dotenv

            load_dotenv()
        except ImportError:  # pragma: no cover - python-dotenv is a dependency
            pass
        api_key = os.getenv("OPENAI_API_KEY")

    mode = "mock (offline, deterministic)" if args.mock else "live"
    print(f"product_generator {__version__} - mode: {mode}")

    try:
        result = run_pipeline(
            config=config,
            api_key=api_key,
            input_path=args.input,
            on_start=None if args.quiet else _print_start,
            on_result=None if args.quiet else _print_result,
        )
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_BAD_CONFIG
    except Exception as error:  # noqa: BLE001 - top-level boundary
        print(f"error: {type(error).__name__}: {error}", file=sys.stderr)
        return EXIT_RUNTIME_ERROR

    _print_summary(result.summary, config.output_path)
    return EXIT_FAILED_PRODUCTS if result.failed else EXIT_OK


def evaluate_main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the deterministic offline evaluation."""
    from .evaluation import main as _evaluate

    return _evaluate(argv)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
