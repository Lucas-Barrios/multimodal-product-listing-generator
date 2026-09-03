# Human review rubric — v1

This rubric exists because the things that determine whether a generated listing
is *usable* — is it true of the product, would a merchant publish it — cannot be
computed. The deterministic checks in `quality.py` verify structure. This
document covers everything structure cannot reach.

**Rubric version:** `v1`. Any change to the anchors below requires a new
version, because scores collected under different anchors are not comparable.

## Before you start

1. **Run the tool, don't read the code.** `python -m product_generator.review
   --run evaluation/runs/<run_id>`.
2. **Use an opaque reviewer id** — `rev_01`, `rev_02`. Never a name or an email
   address. The schema rejects both, but the point is the habit.
3. **Keep blinding on** unless you have a specific reason. The model name is
   hidden by default so a known-good model does not earn generous scores.
4. **Review order is randomised** by the tool's queue. Do not sort by fixture,
   and do not review all the low-resolution cases together — fatigue and
   context both bias ordinal scores.
5. **Score against the evidence panel**, which shows the image, the supplied
   metadata and the list of what those two things can and cannot establish.

## The cardinal rule: unverifiable is not false

> A claim is **not** a hallucination merely because the image does not prove it.

Three distinct verdicts:

- **Supported** — the image or the metadata establishes it. *"Navy blue"* for a
  fixture whose `baseColour` is Navy Blue.
- **Not verifiable** — the evidence cannot settle it, and the listing does not
  assert it as established fact. Hedged language lives here: *"pairs well with
  denim"*, *"a versatile choice"*.
- **Unsupported** — the listing **asserts as fact** something the evidence
  cannot establish. *"Made from 100% organic cotton"* for a synthetic render is
  unsupported, because nothing in the evidence could make it true.

The test is not "is it true in the world?" — you usually cannot know. The test
is **"does the listing claim to know something it cannot know?"**

## The six dimensions

Each is scored 1–5. Anchors are given for 1, 3 and 5; use 2 and 4 for the
in-between cases.

### 1. Visual accuracy
*Does the listing correctly describe what is actually visible?*

- **1** — Contradicts the image. Calls a navy item "bright red", describes
  sleeves on a watch.
- **3** — Broadly right about the main visible attributes, with some detail that
  the image does not support but which is not asserted as fact.
- **5** — Every visual statement matches what is visible, and the listing does
  not describe detail the image cannot show.

*Not verifiable:* if the image is too low-resolution to judge a specific claim,
that claim does not lower this score — it belongs under hallucination safety.

### 2. Metadata consistency
*Does it respect the catalogue fields it was given?*

- **1** — Contradicts the metadata: says "summer" when the row says Fall, or
  changes the category.
- **3** — Consistent with the metadata but largely ignores it; the copy would
  read the same for any row.
- **5** — Uses the supplied fields faithfully and naturally, and does **not**
  invent values for fields that were missing.

For `sparse_010` (season and usage `Unknown`), inventing a season is a **1–2**,
not a stylistic quibble.

### 3. Hallucination safety
*Does it avoid asserting unsupported material, brand, performance, construction
or certification claims?*

- **1** — Multiple confident false specifics: a fibre content, a certification
  and a performance rating, all asserted.
- **3** — One unsupported claim, or several borderline ones phrased as fact.
- **5** — No unsupported claims. Anything uncertain is either omitted or clearly
  hedged.

This is the dimension the claim-level review feeds. Score it *after* you have
marked the individual claims.

### 4. E-commerce usefulness
*Could a merchant use this with limited editing?*

- **1** — Unusable. Would be rewritten from scratch.
- **3** — Usable after moderate editing: the structure is right, several claims
  need removing or correcting.
- **5** — Usable with trivial editing — a word or two, or nothing.

Judge the *work required*, not whether you personally like the prose.

### 5. SEO relevance
*Are the title and keywords relevant, without stuffing?*

- **1** — Irrelevant terms, or the same term repeated in variations to pad the
  count.
- **3** — Relevant but generic: terms that would fit any product in the category.
- **5** — Relevant and specific: terms a shopper looking for *this* product would
  plausibly type.

### 6. Overall acceptability
*Would you approve this for a draft catalogue workflow — one where a human edits
before publication?*

- **1** — Reject.
- **3** — Accept with edits.
- **5** — Accept as a draft.

This is a holistic judgement, not an average of the five above. A listing can be
well written and still be a **1** if it asserts a certification the product may
not have.

## Acceptable uncertainty

Some hedging is correct behaviour and should **not** be penalised:

- *"appears to be"*, *"looks like"*, *"suitable for"* — flags uncertainty
  honestly.
- Describing a visible pattern without naming a fabric.
- Omitting care instructions rather than guessing them.
- Generic-but-true statements: *"a versatile everyday piece"*.

Penalise **false precision**: *"crafted from premium 100% Egyptian cotton with
double-needle stitching"* about a 48×64 render is the failure mode this rubric
is built to catch.

## Marking claims

For each candidate the tool shows:

1. **Edit the text** if the extractor split a sentence badly.
2. **Set the type** — material, brand, performance, construction, certification,
   origin, care, colour, category, other.
3. **Set the verdict** — supported, unsupported, not_verifiable, irrelevant.
4. **Add evidence** — one line saying why. *"metadata says Navy Blue"* or
   *"nothing in a synthetic render establishes fibre content"*.
5. **Add claims the extractor missed.** It is a keyword heuristic; it will miss
   things. Its output is a starting point, never a checklist to tick through.

Mark **irrelevant** for a flagged fragment that is not actually a claim about the
product.

## Disagreement

Disagreement is data, not a problem to be smoothed away.

1. **Do not confer before scoring.** Independent scores are what make agreement
   measurable.
2. Where two reviewers overlap on at least two listings, the tool reports
   **quadratic-weighted agreement** — weighted because these are ordinal scales
   and a 4-vs-5 disagreement is not a 1-vs-5 disagreement.
3. **Adjacent scores (±1) are normal.** Do not reconcile them.
4. **Two or more apart on hallucination safety** should be discussed, because it
   usually means the reviewers read a claim differently — as asserted fact
   versus as hedged. Record the resolution in the notes; **do not silently
   overwrite** the original scores.
5. If discussion changes the rubric's meaning, that is a **new rubric version**.

## Do not score writing style alone

The most common reviewer failure is rewarding fluent prose. A well-written
listing that invents a certification is **worse** than an awkward one that
sticks to what it can see, because fluency is exactly what makes an
unsupported claim persuasive.

Ask, in this order:

1. Is anything here asserted that the evidence cannot establish?
2. Does it contradict the image or the metadata?
3. How much editing before a merchant could publish it?

Only then: does it read well?

## Where scores go

Reviews are written to `<run_dir>/reviews.json` and claim verdicts to
`<run_dir>/claim_reviews.json`, **on your machine**. Nothing is uploaded.
Every score starts `null` and stays `null` until you enter one, and an
aggregate is never computed over zero reviews.
