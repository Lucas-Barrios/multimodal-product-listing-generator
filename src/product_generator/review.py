"""``python -m product_generator.review`` -- the local human-review workflow.

The module is import-safe with no Streamlit installed: the CLI reports what to
install rather than failing at import. The Streamlit UI lives in
:mod:`product_generator.review_app`, imported only when the app actually runs.

Reviews never leave the machine. There is no upload path, no telemetry and no
third-party call anywhere in this workflow.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .claims import aggregate_claims
from .review_schema import aggregate_reviews
from .review_store import ReviewStore

EXIT_OK = 0
EXIT_BAD_CONFIG = 2

APP_PATH = Path(__file__).resolve().parent / "review_app.py"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="product-generator-review",
        description="Review generated listings locally. Nothing is uploaded.",
    )
    parser.add_argument(
        "--run",
        type=Path,
        required=True,
        help="Run directory, e.g. evaluation/runs/<run_id>",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="Print aggregate review status instead of launching the UI.",
    )
    parser.add_argument(
        "--export",
        type=Path,
        default=None,
        help="Write a sanitized aggregate of the reviews collected so far.",
    )
    parser.add_argument("--port", type=int, default=8502, help="Port for the review UI.")
    return parser


def summarize_run(run_dir: Path | str) -> dict[str, Any]:
    """Aggregate whatever review data exists for a run.

    Reports ``not_measured`` rather than a number whenever no human has rated
    anything -- which is the expected state for a fresh run.
    """
    store = ReviewStore(run_dir)
    manifest = store.load_manifest()
    results = store.load_results()
    reviews = store.load_reviews()
    claim_reviews = store.load_claims()

    # Fall back to the run's machine-extracted candidates so the claim summary
    # can report how many are still waiting for a human.
    claims = claim_reviews or [
        claim for result in results for claim in (result.get("claim_candidates") or [])
    ]

    return {
        "run_id": manifest.get("run_id", "unknown"),
        "run_dir": str(run_dir),
        "model": manifest.get("model"),
        "dataset_version": manifest.get("dataset_version"),
        "listings_available": len(results),
        "rubric_version": "v1",
        "human_review": aggregate_reviews(reviews),
        "hallucination": aggregate_claims(claims),
        "note": (
            "Human-review and hallucination figures are reported only where real "
            "reviews exist. See docs/measurement_policy.md for the labels."
        ),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    run_dir = Path(args.run)
    if not run_dir.is_dir():
        print(f"error: run directory not found: {run_dir}", file=sys.stderr)
        return EXIT_BAD_CONFIG

    if args.summary or args.export is not None:
        summary = summarize_run(run_dir)
        if args.export is not None:
            args.export.parent.mkdir(parents=True, exist_ok=True)
            args.export.write_text(json.dumps(summary, indent=2))
            print(f"Sanitized review summary written to {args.export}")
        else:
            print(json.dumps(summary, indent=2))
        return EXIT_OK

    return launch_app(run_dir, args.port)


def launch_app(run_dir: Path, port: int = 8502) -> int:
    """Start the Streamlit review UI, or explain how to install it."""
    if not _streamlit_available():
        print(
            "error: Streamlit is not installed.\n"
            '  pip install -e ".[review]"\n'
            "Or inspect review status without the UI:\n"
            f"  python -m product_generator.review --run {run_dir} --summary",
            file=sys.stderr,
        )
        return EXIT_BAD_CONFIG

    command = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(APP_PATH),
        "--server.port",
        str(port),
        # Local review data must never be sent anywhere.
        "--browser.gatherUsageStats",
        "false",
        "--",
        "--run",
        str(run_dir),
    ]
    print(f"Launching the local review UI for {run_dir} on port {port}")
    return subprocess.call(command)


def _streamlit_available() -> bool:
    from importlib.util import find_spec

    return find_spec("streamlit") is not None


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
