# User and business impact study — protocol v1

**Status: `not_measured`. No participant has run this protocol. No result in
this repository comes from it.**

This document is the design. It exists so that if the study is ever run, it is
run against a protocol written before the results were known.

## Research question

> Does a generated draft listing reduce the time and effort required to produce
> a catalogue listing a merchant would accept, without reducing its quality?

Note what is **not** asked. Not "does the model write well" — that is the
rubric's job. Not "does this increase revenue" — that requires a real business
experiment with real traffic, which this protocol cannot substitute for.

## Design

A within-participant, two-condition comparison.

| Condition | Task |
| --- | --- |
| **Baseline** | The participant writes or edits a listing for a fixture using only the image and the catalogue metadata. |
| **Assisted** | The participant is given the generated draft for a matched fixture and edits it until they would accept it. |

**Matching.** Each participant does both conditions on *different but matched*
fixtures — same category, comparable metadata completeness. A participant who
has already written a listing for a fixture cannot be un-shown it.

**Order randomisation.** Condition order alternates by participant id (odd →
baseline first, even → assisted first). Without this, a learning effect makes
whichever condition came second look faster.

**Blinding.** Participants are not told which condition is hypothesised to be
faster. Quality scoring of the resulting listings is done later, blind to
condition, by a reviewer who was not the author.

## Recruitment assumptions

The protocol assumes participants who plausibly do this work: e-commerce
merchandisers, catalogue editors or copywriters with some product-listing
experience. It does **not** assume they know anything about this project.

Target: **12 participants per condition** — the pre-registered threshold in
`impact.py` below which the analysis refuses to describe differences as
supporting inference. This is a *minimum for indicative results*, not a power
calculation.

## Consent and privacy

Before starting, a participant must be told, and must agree, that:

- Timings, edit counts and accept/reject decisions are recorded.
- Their listings' **text** is recorded; their **identity** is not.
- They are referred to only by an opaque id (`p001`) assigned at recruitment.
  The mapping from id to person is **never** stored in this repository.
- They may stop at any time, and their records are deleted on request.
- No AI-generated content about them is produced, and their data is not used to
  train anything.

The `StudyRecord` schema has no field for a name, an email address, an employer
or a demographic characteristic, and rejects identifiers containing `@` or a
space. This is enforced in code, not just asked for.

## What is recorded

```json
{
  "study_version": "v1",
  "participant_id": "p001",
  "fixture_id": "shirt_001",
  "condition": "baseline | assisted",
  "started_at": null,
  "completed_at": null,
  "time_to_first_acceptable_seconds": null,
  "edit_count": null,
  "accepted": null,
  "quality_score": null,
  "api_cost_usd": null,
  "generation_failed": null,
  "retry_count": null,
  "notes": ""
}
```

- **`time_to_first_acceptable_seconds`** — from when the participant first sees
  the task to when they say the listing is one they would accept. This, not
  total time, is the outcome that matters: a participant polishing a listing
  they already considered acceptable is not doing required work.
- **`edit_count`** — discrete edit actions in the assisted condition; in the
  baseline it is the count of revisions after the first complete draft.
- **`accepted`** — the participant's own accept/reject decision.
- **`quality_score`** — 1–5, assigned later by a blind reviewer.
- **`api_cost_usd`** — from the run telemetry, or `null` when cost is
  `unavailable`.
- **`generation_failed` / `retry_count`** — a failed generation is part of the
  assisted experience and must not be quietly dropped.

## Metrics

Computed by `product_generator.impact.analyse_study`, and **only** when both
conditions have data:

```text
median_time_saving         = median(baseline_time)     - median(assisted_time)
acceptance_rate            = accepted_tasks / tasks_with_an_acceptance_decision
average_edit_count         = mean(edit_count)
cost_per_accepted_listing  = total_assisted_api_cost / accepted_assisted_listings
quality_score_difference   = mean(assisted_quality)    - mean(baseline_quality)
```

Medians rather than means for timing: task times are right-skewed, and one
participant who steps away from their desk should not move the headline number.

Each metric reports its own sample size, because they differ — a participant may
supply a timing but no quality score.

## Exclusion criteria

Decided in advance, so no result can be excluded because it was inconvenient:

- Task abandoned before an accept/reject decision.
- An interruption longer than 5 minutes (self-reported in `notes`).
- A technical failure of the recording tool.
- A participant who has previously seen the generated draft for their baseline
  fixture.

A generation failure in the assisted condition is **not** an exclusion. It is a
real outcome of using the tool and is reported.

## Confounding factors

Anyone quoting a result from this protocol must also quote these:

1. **Synthetic fixtures.** Participants work on rendered images, not photographs
   of real products they know. Real catalogue work carries context this does not.
2. **Learning effects.** Order randomisation reduces but does not eliminate them.
3. **Hawthorne effect.** A timed participant works differently from an unobserved
   one.
4. **Self-assessed acceptability.** "Would you accept this?" is not "did it sell".
5. **No production integration.** Real catalogue workflows involve PIM systems,
   approval chains and style guides that this task omits.
6. **Selection.** Volunteers for an AI tooling study may be unusually favourable
   or unfavourable toward AI tooling.

## Stop conditions

Stop the study and report what exists if:

- API spend for the study exceeds its pre-agreed ceiling.
- A generated listing causes a participant distress or contains harmful content
  (record it, stop, investigate).
- A defect is found in the generation pipeline mid-study — records before and
  after a code change are not comparable and must be reported separately.
- Recruitment stalls below 12 per condition: report the smaller sample honestly
  rather than continuing to accumulate for months.

## How results may and may not be generalised

**May be said, if measured:**

- "In a pilot of N participants on 12 synthetic fixtures, the median time to a
  listing the participant would accept was X seconds lower with a generated
  draft."
- "Participants accepted Y% of assisted listings after editing."
- "Estimated API cost per accepted listing was $Z, using prices dated D."

**May not be said:**

- "The tool makes catalogue teams N% more productive." — a pilot on synthetic
  fixtures does not measure a team.
- "It increases conversion / revenue / SEO ranking." — never measured here.
- "Merchants prefer it." — preference was not asked.
- Anything with a confidence interval or a p-value below the pre-registered
  threshold of 12 participants per condition.

## Projection

`impact.project_time_saving` will extrapolate an observed per-listing saving to
a monthly figure, but only with explicit assumptions attached and the result
labelled `projected`. It refuses to run when nothing was observed. A projection
built on no measurement is a guess wearing a number.
