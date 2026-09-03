"""Local, resumable storage for human reviews and claim verdicts.

Reviews are written to the run's own directory as JSON. Three properties matter:

* **Resumable.** Reviews are keyed by ``(reviewer_id, listing_id)``, so a
  reviewer who closes the tab reopens where they left off.
* **Overwrite-safe.** Saving an existing review requires ``overwrite=True``.
  Nobody loses an hour of work to a double-click.
* **Local.** Everything is written under the run directory. Nothing is uploaded.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .review_schema import ClaimReview, ListingReview

REVIEWS_FILENAME = "reviews.json"
CLAIMS_FILENAME = "claim_reviews.json"


class ReviewConflict(RuntimeError):
    """Raised when saving would silently replace an existing review."""


def _read(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _write(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write-then-rename, so an interrupted save cannot truncate existing work.
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(rows, indent=2))
    temporary.replace(path)


class ReviewStore:
    """Reads and writes one run's reviews."""

    def __init__(self, run_dir: Path | str) -> None:
        self.run_dir = Path(run_dir)
        self.reviews_path = self.run_dir / REVIEWS_FILENAME
        self.claims_path = self.run_dir / CLAIMS_FILENAME

    # -- listing reviews ------------------------------------------------

    def load_reviews(self) -> list[dict[str, Any]]:
        return _read(self.reviews_path)

    def get_review(self, reviewer_id: str, listing_id: str) -> dict[str, Any] | None:
        for row in self.load_reviews():
            if row.get("reviewer_id") == reviewer_id and row.get("listing_id") == listing_id:
                return row
        return None

    def save_review(self, review: ListingReview | dict[str, Any], overwrite: bool = False) -> None:
        """Validate and persist one review.

        Refuses to replace an existing review unless ``overwrite`` is explicit.
        """
        model = (
            review if isinstance(review, ListingReview) else ListingReview.model_validate(review)
        )
        rows = self.load_reviews()

        for index, row in enumerate(rows):
            if (
                row.get("reviewer_id") == model.reviewer_id
                and row.get("listing_id") == model.listing_id
            ):
                if not overwrite:
                    raise ReviewConflict(
                        f"{model.reviewer_id} has already reviewed {model.listing_id}; "
                        "pass overwrite=True to replace it"
                    )
                rows[index] = model.model_dump()
                _write(self.reviews_path, rows)
                return

        rows.append(model.model_dump())
        _write(self.reviews_path, rows)

    def reviewed_listing_ids(self, reviewer_id: str) -> set[str]:
        """Which listings this reviewer has already done -- powers resume."""
        return {
            str(row["listing_id"])
            for row in self.load_reviews()
            if row.get("reviewer_id") == reviewer_id and row.get("listing_id")
        }

    # -- claim reviews --------------------------------------------------

    def load_claims(self) -> list[dict[str, Any]]:
        return _read(self.claims_path)

    def save_claims(self, claims: list[ClaimReview | dict[str, Any]]) -> None:
        """Persist claim verdicts, replacing any prior verdict for the same claim."""
        validated = [
            claim if isinstance(claim, ClaimReview) else ClaimReview.model_validate(claim)
            for claim in claims
        ]
        rows = self.load_claims()
        index = {
            (row.get("listing_id"), row.get("claim_id")): position
            for position, row in enumerate(rows)
        }

        for model in validated:
            key = (model.listing_id, model.claim_id)
            payload = model.model_dump()
            if key in index:
                rows[index[key]] = payload
            else:
                index[key] = len(rows)
                rows.append(payload)

        _write(self.claims_path, rows)

    # -- run contents ---------------------------------------------------

    def load_results(self, results_filename: str = "live_run.jsonl") -> list[dict[str, Any]]:
        """Load the generated listings under review."""
        path = self.run_dir / results_filename
        if not path.is_file():
            candidates = sorted(self.run_dir.glob("*.jsonl"))
            if not candidates:
                return []
            path = candidates[0]
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    def load_manifest(self) -> dict[str, Any]:
        for path in sorted(self.run_dir.glob("*_manifest.json")):
            try:
                return json.loads(path.read_text())
            except json.JSONDecodeError:
                continue
        return {}

    def progress(self, reviewer_id: str, total_listings: int) -> dict[str, Any]:
        done = len(self.reviewed_listing_ids(reviewer_id))
        return {
            "reviewer_id": reviewer_id,
            "reviewed": done,
            "total": total_listings,
            "remaining": max(0, total_listings - done),
            "complete": done >= total_listings and total_listings > 0,
        }
