# Evaluation methodology

This project separates three kinds of claim, because they carry very different
evidential weight. Conflating them is the most common way an AI portfolio
project overclaims.

| Tier | What it is | Can it be automated? | Status here |
| --- | --- | --- | --- |
| 1. Deterministic checks | Schema validity and derived counts | Yes, fully | **Implemented and measured** |
| 2. Human review | Visual accuracy, hallucination, usefulness | No | **Template only — no labelled data** |
| 3. Operational metrics | Success rate, retries, latency, tokens, cost | Yes, but mode-dependent | **Implemented; mock values are not live performance** |

## Tier 1 — Deterministic checks

Computed in Python, never by the language model. See
[`quality.py`](../src/product_generator/quality.py).

| Check | Rule |
| --- | --- |
| `schema_valid` | Parses against `ProductListing`, unknown fields rejected |
| `title_under_60_chars` | `len(title.strip()) <= 60` and non-empty |
| `description_word_count` | 150–200 words via an explicit token regex |
| `feature_count` | 5–7 non-empty items |
| `keyword_count` | 10–15 distinct, case-insensitively de-duplicated terms |

`quality_checks_passed` is the conjunction of all of the above. These checks
are also enforced at parse time, so a non-conforming response is rejected
rather than scored and stored.

Run it:

```bash
python -m product_generator.evaluation
```

This is fully offline and deterministic. It writes
`outputs/evaluation_report.json` and exits non-zero if any listing fails.

### What this actually proves

That the validation layer computes derived values correctly and accepts
conforming output. It does **not** prove that a live model produces good
listings — the mock client is built to produce conforming output by
construction. Tier 1 tests the harness, not the model.

## Tier 2 — Human review

These dimensions cannot be computed and are not automated here:

- **Visual accuracy** — does the copy describe what is actually in the image?
- **Hallucinated attributes** — materials, features or details not visible.
- **Description usefulness** — would this help a shopper decide?
- **SEO relevance** — are keywords plausible search terms, not filler?
- **Brand/style appropriateness** — does the register fit the product?

**No human-labelled dataset exists for this project.** The evaluation command
emits a blank review template (in the `human_review.template` field of the
report) with a 1–5 scale and `null` scores. Any number in those fields must be
put there by a human reviewer. No scores are claimed anywhere in this
repository.

To build a labelled set: run live mode over a sample, have a reviewer fill the
template, and only then report inter-rater agreement and per-dimension scores.

## Tier 3 — Operational metrics

Collected per request as safe metadata: attempts, latency, model, status,
error category, token usage and estimated cost.

- **Success rate** — successful / processed.
- **Retry rate** — fraction of products needing more than one attempt.
- **Latency** — wall-clock seconds per request, measured with a monotonic clock.
- **Token usage** — read from the SDK response; reported as `unavailable` when
  the provider does not return it.
- **Estimated cost** — token counts times published list prices in
  `MODEL_PRICING_PER_MTOK`. This is an **estimate from list prices, not billing
  data**, and is reported as `unavailable` for unrecognised models.

### The mock-mode caveat

Under `--mock`, all Tier 3 numbers describe the local fake client:

- Latency is local execution time (near zero), not network round-trip.
- Token counts are fixed fixture values used to exercise the cost path.
- Success rate is 100% because the fake is built to succeed.

These are **not** production performance figures and are labelled as such in
the report's `caveat` field.

## Cost and latency methodology

For a real estimate you need live runs. The method:

1. Run live mode over N products with `--num-products N`.
2. Read `total_tokens` and `total_estimated_cost_usd` from the summary.
3. Divide by N for a per-listing figure.
4. Multiply by expected catalogue size for a projection.

Caveats that matter: image tokens dominate the prompt cost and scale with
resolution; list prices change; retries multiply cost; and a single run is not
a distribution. Report a range from repeated runs, not one number.

**No live-run cost or latency figures are published in this repository**,
because none have been measured under conditions worth generalising from.
