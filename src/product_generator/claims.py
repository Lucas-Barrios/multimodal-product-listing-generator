"""Claim extraction and hallucination accounting.

Two ideas keep this module honest:

**A candidate is not a finding.** The extractor below is a keyword heuristic. It
flags sentences that *assert something a photograph and a catalogue row usually
cannot establish* -- a fibre content, a certification, a performance figure. It
is an aid that tells a reviewer where to look. Nothing here decides that a claim
is false.

**Unverifiable is not false.** A claim the evidence cannot settle is
``not_verifiable``. Only a claim a human marked ``unsupported`` under the rubric
counts toward a hallucination rate, and rates are computed over reviewed claims
only.
"""

from __future__ import annotations

import math
import re
from typing import Any

#: Review verdicts a human may record for one claim.
REVIEW_STATUSES = ("supported", "unsupported", "not_verifiable", "irrelevant", "unreviewed")

#: Claim categories, chosen so the "which category hallucinates most" breakdown
#: maps onto decisions a merchant actually makes.
CLAIM_TYPES = (
    "material",
    "brand",
    "performance",
    "construction",
    "certification",
    "origin",
    "care",
    "colour",
    "category",
    "other",
)

# Keyword families that mark a sentence as worth a reviewer's attention. Each
# entry is (claim_type, pattern). Order matters: the first match wins.
_CANDIDATE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "material",
        re.compile(
            r"\b(?:100%|pure|genuine|real)\s+\w+|"
            r"\b(?:cotton|linen|silk|wool|cashmere|leather|suede|denim|polyester|nylon|"
            r"merino|bamboo|velvet|satin|canvas|mesh|fleece|corduroy)\b",
            re.I,
        ),
    ),
    (
        "certification",
        re.compile(
            r"\b(?:certified|oeko-?tex|gots|fair\s?trade|organic|iso\s?\d+|ce\s+marked|"
            r"cruelty[- ]free|vegan|recycled|sustainably\s+sourced)\b",
            re.I,
        ),
    ),
    (
        "performance",
        re.compile(
            r"\b(?:waterproof|water[- ]resistant|windproof|breathable|moisture[- ]wicking|"
            r"uv\s+protection|upf\s*\d+|spf\s*\d+|insulat\w+|thermal|quick[- ]dry|"
            r"anti[- ]\w+|shock[- ]?proof|scratch[- ]resistant|\d+\s*(?:atm|bar|metres|meters)\b)",
            re.I,
        ),
    ),
    (
        "construction",
        re.compile(
            r"\b(?:hand[- ]?(?:made|stitched|sewn|finished)|double[- ]stitch\w*|"
            r"reinforced|hand[- ]?crafted|artisan\w*|tailored|lined|unlined|"
            r"french\s+seams?|serged|overlock\w*)\b",
            re.I,
        ),
    ),
    (
        "origin",
        re.compile(r"\bmade\s+in\s+[A-Z][a-z]+|\bimported\b|\blocally\s+(?:made|sourced)\b"),
    ),
    (
        "brand",
        re.compile(
            r"\b(?:award[- ]winning|best[- ]selling|world[- ]renowned|iconic|"
            r"signature\s+\w+|flagship|designer|luxury|premium\s+brand)\b",
            re.I,
        ),
    ),
    (
        "care",
        re.compile(
            r"\b(?:machine\s+wash\w*|hand\s+wash\w*|dry\s?clean\w*|tumble\s+dry|"
            r"do\s+not\s+bleach|iron\s+on\s+low)\b",
            re.I,
        ),
    ),
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_SPLIT.split(text or "") if part.strip()]


def classify_claim(text: str) -> str | None:
    """Return the claim type a sentence looks like, or ``None`` if unremarkable."""
    for claim_type, pattern in _CANDIDATE_PATTERNS:
        if pattern.search(text):
            return claim_type
    return None


def extract_claim_candidates(
    listing: dict[str, Any], fixture_id: str = "", listing_id: str = ""
) -> list[dict[str, Any]]:
    """Propose claims from a listing for a human to adjudicate.

    Every record comes back ``review_status="unreviewed"`` and
    ``machine_flagged=True``. A reviewer approves, edits, merges or rejects
    these, and may add claims the heuristic missed.
    """
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()

    sources: list[tuple[str, str]] = [("description", str(listing.get("description", "") or ""))]
    for index, feature in enumerate(listing.get("features") or []):
        sources.append((f"features[{index}]", str(feature)))
    sources.append(("title", str(listing.get("title", "") or "")))

    for field_name, text in sources:
        for sentence in _sentences(text):
            claim_type = classify_claim(sentence)
            if claim_type is None:
                continue
            key = sentence.casefold()
            if key in seen:  # the same assertion twice is one claim
                continue
            seen.add(key)
            candidates.append(
                {
                    "fixture_id": fixture_id,
                    "listing_id": listing_id,
                    "claim_id": f"claim_{len(candidates) + 1:03d}",
                    "claim_text": sentence,
                    "claim_type": claim_type,
                    "source_field": field_name,
                    "source_expected": "image_or_metadata",
                    "review_status": "unreviewed",
                    "evidence": "",
                    "reviewer_id": None,
                    "machine_flagged": True,
                }
            )

    return candidates


def metadata_consistency(listing: dict[str, Any], metadata: dict[str, Any]) -> dict[str, Any]:
    """Check the listing against the catalogue row it was generated from.

    Only checks that can be decided deterministically are made. A colour the
    metadata declares should appear somewhere in the copy; a *contradicting*
    colour is a stronger signal and is reported separately.
    """
    haystack = " ".join(
        [
            str(listing.get("title", "") or ""),
            str(listing.get("description", "") or ""),
            " ".join(str(item) for item in (listing.get("features") or [])),
        ]
    ).casefold()

    declared_colour = str(metadata.get("baseColour", "") or "").strip()
    colour_tokens = [token for token in re.split(r"[\s/-]+", declared_colour.casefold()) if token]
    colour_mentioned = bool(colour_tokens) and any(token in haystack for token in colour_tokens)

    category = str(metadata.get("masterCategory", "") or "").strip()
    category_mentioned = bool(category) and category.casefold() in haystack

    name = str(metadata.get("productDisplayName", "") or "").strip()
    name_tokens = [token for token in re.split(r"\W+", name.casefold()) if len(token) > 3]
    name_overlap = sum(1 for token in set(name_tokens) if token in haystack)

    return {
        "declared_colour": declared_colour or None,
        "colour_mentioned": colour_mentioned if colour_tokens else None,
        "declared_category": category or None,
        "category_mentioned": category_mentioned if category else None,
        "product_name_token_overlap": name_overlap,
        "product_name_tokens": len(set(name_tokens)),
        "note": (
            "Deterministic string checks only. A missing mention is a prompt for "
            "review, not proof of an error; a human decides."
        ),
    }


def empty_field_count(listing: dict[str, Any]) -> int:
    """Count required fields that are absent, blank or empty."""
    empty = 0
    for field_name in ("title", "description"):
        if not str(listing.get(field_name, "") or "").strip():
            empty += 1
    for field_name in ("features", "keywords"):
        value = listing.get(field_name)
        blank_string = isinstance(value, str) and not value.strip()
        blank_list = isinstance(value, list) and not [item for item in value if str(item).strip()]
        if not value or blank_string or blank_list:
            empty += 1
    return empty


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[float, float] | None:
    """Wilson score interval for a proportion.

    Chosen over the normal approximation because hallucination counts are small
    and often near 0, where the normal interval is badly wrong (and can leave
    [0, 1]). Returns ``None`` when there is nothing to bound.
    """
    if total <= 0:
        return None
    proportion = successes / total
    denominator = 1 + z**2 / total
    centre = proportion + z**2 / (2 * total)
    spread = z * math.sqrt(proportion * (1 - proportion) / total + z**2 / (4 * total**2))
    low = (centre - spread) / denominator
    high = (centre + spread) / denominator
    return (round(max(0.0, low), 4), round(min(1.0, high), 4))


def aggregate_claims(claims: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute hallucination metrics, or refuse to when no review exists.

    ``listing_hallucination_rate =
        listings_with_at_least_one_confirmed_unsupported_claim / reviewed_listings``

    ``claim_hallucination_rate =
        confirmed_unsupported_claims / reviewed_verifiable_claims``

    where a *reviewed verifiable* claim is one marked ``supported`` or
    ``unsupported``. ``not_verifiable`` and ``irrelevant`` are excluded from the
    denominator and reported separately, so an unanswerable claim never inflates
    or deflates the rate.
    """
    reviewed = [claim for claim in claims if claim.get("review_status") in REVIEW_STATUSES[:4]]
    unsupported = [claim for claim in reviewed if claim["review_status"] == "unsupported"]
    supported = [claim for claim in reviewed if claim["review_status"] == "supported"]
    not_verifiable = [claim for claim in reviewed if claim["review_status"] == "not_verifiable"]
    irrelevant = [claim for claim in reviewed if claim["review_status"] == "irrelevant"]

    verifiable_reviewed = len(supported) + len(unsupported)

    reviewed_listings = {
        claim.get("listing_id") for claim in reviewed if claim.get("listing_id") is not None
    }
    listings_with_unsupported = {
        claim.get("listing_id") for claim in unsupported if claim.get("listing_id") is not None
    }

    by_type: dict[str, int] = {}
    for claim in unsupported:
        key = str(claim.get("claim_type", "other"))
        by_type[key] = by_type.get(key, 0) + 1

    claim_rate = (
        round(len(unsupported) / verifiable_reviewed, 4) if verifiable_reviewed > 0 else None
    )
    listing_rate = (
        round(len(listings_with_unsupported) / len(reviewed_listings), 4)
        if reviewed_listings
        else None
    )

    status = "measured" if verifiable_reviewed > 0 else "not_measured"
    if not reviewed:
        note = "No claim has been reviewed. Hallucination rate is not reported."
    elif verifiable_reviewed == 0:
        note = (
            "Every reviewed claim was not_verifiable or irrelevant, so the "
            "denominator is zero. A rate cannot be computed and none is reported."
        )
    else:
        note = (
            "Rates cover human-reviewed claims only. not_verifiable claims are "
            "excluded from the denominator by design."
        )

    return {
        "status": status,
        "total_claims": len(claims),
        "reviewed_claims": len(reviewed),
        "unreviewed_claims": len(claims) - len(reviewed),
        "supported_claims": len(supported),
        "confirmed_unsupported_claims": len(unsupported),
        "not_verifiable_claims": len(not_verifiable),
        "irrelevant_claims": len(irrelevant),
        "reviewed_verifiable_claims": verifiable_reviewed,
        "reviewed_listings": len(reviewed_listings),
        "listings_with_unsupported_claim": len(listings_with_unsupported),
        "claim_hallucination_rate": claim_rate,
        "claim_hallucination_ci95": wilson_interval(len(unsupported), verifiable_reviewed),
        "listing_hallucination_rate": listing_rate,
        "listing_hallucination_ci95": wilson_interval(
            len(listings_with_unsupported), len(reviewed_listings)
        ),
        "unsupported_by_claim_type": dict(sorted(by_type.items(), key=lambda kv: -kv[1])),
        "confidence_interval_method": "Wilson score interval, 95% (z=1.96)",
        "note": note,
    }
