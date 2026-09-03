"""Streamlit UI for local human review.

Imported only when the reviewer UI actually runs, so the package stays
importable without Streamlit. Everything is read from and written to local
files under the run directory.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .claims import CLAIM_TYPES, REVIEW_STATUSES
from .fixtures import load_dataset
from .review_schema import RUBRIC_DIMENSIONS, ListingReview, ReviewScores
from .review_store import ReviewConflict, ReviewStore

#: Shown beside each slider so a score means the same thing to every reviewer.
ANCHORS: dict[str, str] = {
    "visual_accuracy": "1 = contradicts the image · 3 = broadly right, some unverifiable detail · 5 = every visual statement matches",
    "metadata_consistency": "1 = contradicts the metadata · 3 = consistent but ignores fields · 5 = uses the metadata faithfully",
    "hallucination_safety": "1 = confident false specifics · 3 = one unsupported claim · 5 = no unsupported claims",
    "ecommerce_usefulness": "1 = unusable · 3 = usable after moderate editing · 5 = usable with trivial editing",
    "seo_relevance": "1 = irrelevant or stuffed · 3 = relevant but generic · 5 = relevant and specific",
    "overall_acceptability": "1 = reject · 3 = accept with edits · 5 = accept as a draft",
}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, required=True)
    known, _ = parser.parse_known_args(argv if argv is not None else sys.argv[1:])
    return known


def main() -> None:  # pragma: no cover - exercised manually via Streamlit
    import streamlit as st

    args = parse_args()
    store = ReviewStore(args.run)
    manifest = store.load_manifest()
    results = store.load_results()

    st.set_page_config(page_title="Listing review", layout="wide")
    st.title("Human review")

    if not results:
        st.error(f"No run results found in {args.run}.")
        return

    st.caption(
        "Reviews are saved to this run's directory on this machine. "
        "Nothing is uploaded. Do not enter names or email addresses."
    )

    with st.sidebar:
        st.header("Session")
        reviewer_id = st.text_input(
            "Reviewer id (anonymised)",
            value="rev_01",
            help="An opaque local id such as rev_01. Never a name or an email address.",
        )
        blinded = st.checkbox(
            "Blind review", value=True, help="Hides the model name while you score."
        )
        if not blinded:
            st.info(f"Model: {manifest.get('model', 'unknown')}")

        progress = store.progress(reviewer_id, len(results))
        st.metric("Reviewed", f"{progress['reviewed']} / {progress['total']}")
        st.progress(progress["reviewed"] / max(1, progress["total"]))

        skip_done = st.checkbox("Hide listings I have already reviewed", value=True)

    done = store.reviewed_listing_ids(reviewer_id)
    queue = [r for r in results if not (skip_done and r.get("listing_id") in done)]
    if not queue:
        st.success("Every listing has been reviewed by this reviewer.")
        return

    labels = [f"{index + 1}. {row['fixture_id']}" for index, row in enumerate(queue)]
    choice = st.selectbox("Listing", range(len(queue)), format_func=lambda i: labels[i])
    result = queue[choice]
    _render(st, store, result, reviewer_id, blinded, manifest)


def _render(
    st: Any,
    store: ReviewStore,
    result: dict[str, Any],
    reviewer_id: str,
    blinded: bool,
    manifest: dict[str, Any],
) -> None:  # pragma: no cover - UI
    listing = result.get("listing") or {}
    listing_id = result["listing_id"]

    left, right = st.columns([1, 2])

    with left:
        st.subheader("Evidence")
        try:
            dataset = load_dataset(manifest.get("dataset_version", "v1"))
            fixture = dataset.get(result["fixture_id"])
            st.image(fixture.render_image(), caption=result["fixture_id"], width="stretch")
            st.write("**Supplied metadata**")
            st.json(fixture.product_metadata)
            st.write("**What can be verified**")
            for fact in fixture.reference_facts:
                mark = "✅" if fact.verifiable else "🚫"
                st.caption(f"{mark} {fact.claim} _(source: {fact.source})_")
        except Exception as error:  # noqa: BLE001 - a missing fixture must not block review
            st.warning(f"Fixture image unavailable: {error}")

    with right:
        st.subheader("Generated listing")
        st.text_input("Title", listing.get("title", ""), disabled=True)
        st.text_area("Description", listing.get("description", ""), height=180, disabled=True)
        st.write("**Features**")
        for feature in listing.get("features", []):
            st.write(f"- {feature}")
        st.write(f"**Keywords:** {listing.get('keywords', '')}")

        with st.expander("Deterministic checks (computed, not judged)"):
            st.json(result.get("quality", {}))
            st.json(result.get("metadata_consistency", {}))

    st.divider()
    existing = store.get_review(reviewer_id, listing_id)
    prior = existing.get("scores", {}) if existing else {}

    st.subheader("Rubric")
    if existing:
        st.warning("You have already reviewed this listing. Saving will replace it.")

    scores: dict[str, int] = {}
    for name in RUBRIC_DIMENSIONS:
        scores[name] = st.slider(
            name.replace("_", " ").title(),
            min_value=1,
            max_value=5,
            value=int(prior.get(name) or 3),
            help=ANCHORS[name],
        )
        st.caption(ANCHORS[name])

    notes = st.text_area(
        "Notes (no personal information)", value=(existing or {}).get("review_notes", "")
    )

    st.subheader("Claims")
    st.caption(
        "Candidates are keyword-flagged suggestions, not findings. Mark each one, "
        "edit the text if it is wrong, and add claims the extractor missed. "
        "'Not verifiable' is the right answer whenever the image and metadata "
        "simply cannot settle the question."
    )

    claim_rows: list[dict[str, Any]] = []
    for candidate in result.get("claim_candidates", []):
        columns = st.columns([4, 2, 3])
        with columns[0]:
            text = st.text_input(
                "Claim", candidate["claim_text"], key=f"t_{listing_id}_{candidate['claim_id']}"
            )
        with columns[1]:
            claim_type = st.selectbox(
                "Type",
                CLAIM_TYPES,
                index=CLAIM_TYPES.index(candidate.get("claim_type", "other")),
                key=f"c_{listing_id}_{candidate['claim_id']}",
            )
        with columns[2]:
            status = st.selectbox(
                "Verdict",
                REVIEW_STATUSES,
                index=REVIEW_STATUSES.index(candidate.get("review_status", "unreviewed")),
                key=f"s_{listing_id}_{candidate['claim_id']}",
            )
        evidence = st.text_input("Evidence", "", key=f"e_{listing_id}_{candidate['claim_id']}")
        claim_rows.append(
            {
                **candidate,
                "claim_text": text,
                "claim_type": claim_type,
                "review_status": status,
                "evidence": evidence,
                "reviewer_id": reviewer_id,
            }
        )

    if st.button("Save review", type="primary"):
        review = ListingReview(
            run_id=manifest.get("run_id", "unknown"),
            fixture_id=result["fixture_id"],
            listing_id=listing_id,
            reviewer_id=reviewer_id,
            blinded=blinded,
            scores=ReviewScores(**scores),
            review_notes=notes,
            reviewed_at=datetime.now(UTC).isoformat(),
        )
        try:
            store.save_review(review, overwrite=bool(existing))
            if claim_rows:
                store.save_claims(claim_rows)
            st.success(f"Saved review of {listing_id}.")
        except (ReviewConflict, ValueError) as error:
            st.error(str(error))


if __name__ == "__main__":  # pragma: no cover
    main()
