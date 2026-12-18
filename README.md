# Multimodal AI Product Listing Generator

[![CI](https://github.com/Lucas-Barrios/multimodal-product-listing-generator/actions/workflows/ci.yml/badge.svg)](https://github.com/Lucas-Barrios/multimodal-product-listing-generator/actions/workflows/ci.yml)
[![Coverage](https://img.shields.io/badge/coverage-98.26%25-brightgreen)](docs/evaluation.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)

**Portfolio case study:** [Read the case study](https://lucasbarrios.co/work/multimodal-product-listing-generator) · **Interactive deterministic demo:** [Try the demo](https://lucasbarrios.co/work/multimodal-product-listing-generator/demo)

**A tested multimodal AI engineering case study that turns product images and
catalogue metadata into validated e-commerce listings using Python, OpenAI
GPT-4o Vision, Pydantic, and deterministic quality checks.**

> The portfolio demo is deterministic and credential-free. It demonstrates the
> validation and evaluation harness, not live model quality or business impact.

It demonstrates structured output validation, retry-safe API integration,
deterministic error handling, batch processing, safe logging, offline testing
with fake model clients, and explicit measurement boundaries for live model
quality.

The coverage badge is **static**, updated by hand when the baseline changes: no
coverage service is configured for this repository. It records a local
`pytest --cov` run: 98.26% across 514 tests, verified 2026-09-03. CI enforces a
90% floor on every push, so the badge cannot silently overstate an unenforced
number.

## Quickstart

Run the deterministic offline demo with no API key and no network access:

```bash
git clone https://github.com/Lucas-Barrios/multimodal-product-listing-generator.git
cd multimodal-product-listing-generator
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m product_generator --mock
```

Run deterministic quality checks:

```bash
python -m product_generator.evaluation
```

Both commands need **no credentials and no network access**, and are the
fastest way to see the whole pipeline work. For live benchmarking, follow the
gated instructions in [the evaluation documentation](docs/evaluation.md). Live
calls are never made by the default commands.

---

## 1. The problem

Retailers with large catalogues need a title, description, feature list and SEO
keywords for every product. Writing them by hand does not scale, and the naive
LLM approach (prompt a vision model and store whatever comes back) fails in
production for reasons that have little to do with the model:

- The model returns prose around its JSON, or wraps it in markdown fences.
- It ignores stated length limits: a 74-character title breaks the product page.
- A transient 429 kills a batch halfway through.
- Retrying a 401 burns time and money and can never succeed.
- Debug logging writes megabytes of base64 image data to disk.
- There is no way to test any of it without spending money on API calls.

This project is about the engineering that sits around the model call.

## 2. What was built

A small Python package with one job, done carefully.

| Capability | How |
| --- | --- |
| Strict output contract | Pydantic models enforce title ≤ 60 chars, 150 to 200 word description, 5 to 7 features, 10 to 15 distinct keywords. Unknown fields rejected. |
| Defensive parsing | Handles plain JSON, ```json fences and bare fences; malformed output raises a typed `ParseError` rather than corrupting results. |
| Selective retries | Retries rate limits, timeouts, connection failures and 5xx. Never retries auth failures, bad requests or unknown models. |
| Backoff | Exponential with full jitter, capped at 30s, honouring `Retry-After`. |
| Safe logging | Base64 payloads, API keys and auth headers are redacted by a filter on every handler. Verified by a DEBUG-level end-to-end test. |
| Deterministic quality scoring | Every derived count is computed in Python, never by the model. |
| Offline mode | A fake client produces deterministic conforming output. Tests fail if anything opens a socket. |
| Observability | Per-request attempts, latency, tokens and estimated cost as safe metadata. |

## 3. Architecture

```mermaid
flowchart TB
    subgraph sources["Product source"]
        HF["HuggingFace dataset<br/>ashraq/fashion-product-images-small"]
        FX["Local JSON fixtures<br/>(offline)"]
    end

    subgraph core["Core pipeline"]
        direction TB
        MD["models.py<br/>input validation"]
        PR["prompts.py<br/>prompt construction"]
        OC["openai_client.py<br/>selective retry + backoff"]
        PA["parsing.py<br/>fence stripping + strict validation"]
        QU["quality.py<br/>deterministic scoring"]
    end

    subgraph transport["Transport (injected)"]
        LIVE["OpenAI SDK<br/>gpt-4o vision"]
        FAKE["FakeOpenAIClient<br/>deterministic, offline"]
    end

    HF --> MD
    FX --> MD
    MD --> PR --> OC
    OC <--> LIVE
    OC <--> FAKE
    OC --> PA --> QU --> OUT["outputs/*.json<br/>listing + quality + api metadata"]

    LOG["logging_utils.py<br/>redaction filter"] -.guards.-> OC
    LOG -.guards.-> PA
```

The dependency rule: `models`, `prompts`, `parsing` and `quality` are pure: no
I/O, no SDK imports, no network. `openai_client` owns the transport.
`pipeline` orchestrates. `cli` owns all console output. Every module is safe to
import, which is enforced by a test.

**Key files:** [`models.py`](src/product_generator/models.py) ·
[`openai_client.py`](src/product_generator/openai_client.py) ·
[`pipeline.py`](src/product_generator/pipeline.py) ·
[`quality.py`](src/product_generator/quality.py) ·
[`logging_utils.py`](src/product_generator/logging_utils.py) ·
[`evaluation.md`](docs/evaluation.md)

## 4. Technologies

Python 3.11+ · OpenAI SDK (gpt-4o vision) · Pydantic v2 · Pillow ·
HuggingFace `datasets` (optional, live mode only) · pytest + pytest-cov ·
ruff · GitHub Actions

## 5. Running it

### Offline (no key, no network)

```bash
python -m product_generator --mock
```

### Live mode

```bash
cp .env.example .env          # then add your real key
pip install -e ".[dev,dataset]"   # dataset extra enables HuggingFace loading
python -m product_generator --num-products 3 --model gpt-4o
```

### Evaluation, review and demo

```bash
# Deterministic offline evaluation (no key, no network)
python -m product_generator.evaluation

# Estimate a live benchmark's requests and worst-case spend -- sends nothing
python -m product_generator.evaluation --live --dry-run \
  --model gpt-4o --max-examples 10 --max-cost-usd 2.00

# Local human review of a completed run
python -m product_generator.review --run evaluation/runs/<run_id>

# Public demo, offline mode (deterministic is the default; no key, no network)
pip install -e ".[demo]" && streamlit run demo/app.py
```

See [§7](#7-evidence-what-is-measured-and-what-is-not) for what each of these
does and does not establish.

### All options

```bash
python -m product_generator \
  --model gpt-4o \
  --num-products 3 \
  --price 49.99 \
  --input fixtures/sample_products.json \
  --output outputs/product_listings.json \
  --request-delay 2 \
  --max-retries 3 \
  --timeout 60 \
  --log-level INFO
```

Exit codes: `0` success · `1` some products failed · `2` invalid configuration
or missing credentials · `3` unexpected runtime error.

## 6. Example

**Input** (`fixtures/sample_products.json`, image generated locally):

```json
{
  "id": 15970,
  "productDisplayName": "Turtle Check Men Navy Blue Shirt",
  "masterCategory": "Apparel",
  "baseColour": "Navy Blue",
  "season": "Fall",
  "usage": "Casual"
}
```

**Output record** (abbreviated, from an actual `--mock` run):

```json
{
  "id": 15970,
  "product_name": "Turtle Check Men Navy Blue Shirt",
  "status": "success",
  "listing": { "title": "...", "description": "...", "features": ["..."], "keywords": "..." },
  "quality": {
    "schema_valid": true,
    "title_under_60_chars": true,
    "description_word_count": 164,
    "feature_count": 6,
    "keyword_count": 12,
    "quality_checks_passed": true
  },
  "api": {
    "status": "success", "model": "gpt-4o", "attempts": 1,
    "usage": { "total_tokens": 1520 },
    "estimated_cost_usd": 0.0062, "cost_available": true
  }
}
```

> The `api` values above come from the deterministic mock client. They are
> fixture values that exercise the cost path, not live API measurements.

## 7. Evidence: what is measured, and what is not

This project reports four kinds of evidence and never mixes them. The labels
below are defined in
[`docs/measurement_policy.md`](docs/measurement_policy.md).

| Layer | Status | What it establishes |
| --- | --- | --- |
| **Offline harness** | `measured` | The engineering works: validation, retries, redaction, determinism. |
| **Live model** | `implemented_not_yet_measured` | Machinery to measure real usage, cost, latency and failures exists; **no live run has been executed.** |
| **Human review** | `implemented_not_yet_measured` | Rubric and review tool exist; **no reviewer has scored anything.** |
| **User / business impact** | `not_measured` | Protocol and schema exist; **no participant has run the study.** |

### 7.1 Offline harness evidence: `measured`

```bash
ruff check . && ruff format --check .                     # lint
pytest --cov=product_generator --cov-fail-under=90        # tests + coverage
python -m product_generator --mock                        # offline demo
python -m product_generator.evaluation                    # deterministic evaluation
```

Observed on this repository (Python 3.13.9, macOS, openai 2.35.1):

| Metric | Result |
| --- | --- |
| Tests | 514 passing, 0 failing |
| Coverage (core package) | 98.26%, gate at 90% |
| Lint | `ruff check` clean, `ruff format --check` clean |
| Offline demo | 3/3 listings, exit 0, sockets blocked |
| Deterministic evaluation | 3/3 quality checks passed |
| Import safety | Every module inert on import (enforced by test) |
| Logging safety | No base64, key or auth header reaches a log record at DEBUG |

**What this does *not* mean.** A 3/3 mock pass rate is a property of the
deterministic fixture, not a model result. It proves the validation layer
accepts conforming output and computes derived values correctly. It says
nothing about the quality of what a real model returns.

### 7.2 Live model evidence: `implemented_not_yet_measured`

A gated benchmark exists and captures, per call: prompt/completion/total
tokens, model, response id, start and end timestamps, wall-clock latency,
retry count, final status, error category and estimated cost.

```bash
# Estimate requests and worst-case spend. Sends nothing. Needs no key.
python -m product_generator.evaluation \
  --live --dry-run --model gpt-4o --max-examples 10 --max-cost-usd 2.00

# A real run. Every flag below is required; omitting any one refuses the run.
python -m product_generator.evaluation \
  --live --confirm-live \
  --model gpt-4o \
  --dataset-version v1 \
  --max-examples 10 \
  --max-cost-usd 2.00 \
  --output evaluation/runs/live_run.jsonl
```

| Field | Value |
| --- | --- |
| Model | not measured, no run executed yet |
| SDK version | openai 2.35.1 (installed; recorded in every manifest) |
| Dataset version | `v1`, 12 synthetic fixtures |
| Run date | not measured |
| Examples | not measured |
| Token usage | not measured |
| Cost | `unavailable`: no dated prices configured in `config/pricing.json` |
| Latency distribution | not measured |
| Failure rate | not measured |

**Artifacts** land in `evaluation/runs/` (gitignored) as a JSONL result file
plus a manifest recording run id, dataset version and commit, model, SDK
version, timestamps, attempt counts, budget and latency. Publish one with
`--export-run`, which strips through an allowlist and refuses to write if the
output would contain a key, an image payload or an auth header.

### 7.3 Human evidence: `implemented_not_yet_measured`

```bash
python -m product_generator.review --run evaluation/runs/<run_id>
python -m product_generator.review --run evaluation/runs/<run_id> --summary
```

| Field | Value |
| --- | --- |
| Rubric version | `v1`, see [`docs/human_review_rubric.md`](docs/human_review_rubric.md) |
| Reviewers | **0** |
| Reviewed listings | **0** |
| Visual accuracy | not measured |
| Hallucination rate | not measured |
| Inter-rater agreement | not measured; needs two reviewers overlapping on ≥ 2 listings |

Six dimensions scored 1 to 5 with anchors at 1, 3 and 5: visual accuracy, metadata
consistency, hallucination safety, e-commerce usefulness, SEO relevance,
overall acceptability. Every score is `null` until a person enters one, and
`aggregate_reviews` returns `not_measured` rather than an average over zero
reviews.

**Hallucination is defined carefully.** A claim is not a hallucination merely
because the image cannot prove it. That is `not_verifiable`, and it is
excluded from the denominator. Only a human-confirmed `unsupported` claim
counts:

```text
listing_hallucination_rate = listings_with_≥1_confirmed_unsupported_claim / reviewed_listings
claim_hallucination_rate   = confirmed_unsupported_claims / reviewed_verifiable_claims
```

Intervals use the Wilson score method. The extractor proposes candidates by
keyword; **it is an aid to review, never ground truth.**

### 7.4 User and business evidence: `not_measured`

| Field | Value |
| --- | --- |
| Participants | **0** |
| Protocol | baseline vs. assisted, within-participant, order-randomised, see [`docs/impact_study.md`](docs/impact_study.md) |
| Time to acceptable output | not measured |
| Edit counts | not measured |
| Acceptance rate | not measured |
| Cost per accepted listing | not measured |
| Revenue / conversion impact | **unclaimed**: needs a real business experiment, never run here |

Formulas are implemented in `product_generator.impact` and refuse to compute
until records for both conditions exist.

## 8. Public demo

> **Deployment URL: not yet provisioned.** The app is built and verified
> locally; it has **not** been deployed, because this environment has no hosting
> credentials. No URL appears anywhere in this repository because none exists
> yet. See [`DEPLOYMENT.md`](DEPLOYMENT.md).

### Run it locally

```bash
pip install -e ".[demo]"
streamlit run demo/app.py            # deterministic by default: no key, no network, no cost
```

`DEMO_MODE` is optional. With nothing set, the demo runs deterministically,
offline, against a built-in fixture. Setting it explicitly is equivalent:

```bash
DEMO_MODE=deterministic streamlit run demo/app.py   # same as the default
DEMO_MODE=live streamlit run demo/app.py            # opt-in; needs a key; costs money
```

### Configuration

`DEMO_MODE` resolves from the **process environment** first, then from
server-side **`st.secrets`**, and defaults to `deterministic` when neither
provides a value. Whitespace and case are normalised. An unrecognised value is
a configuration error that fails closed, so the demo never silently falls into
live mode.

| Mode | API key | Network | Cost | Output |
| --- | --- | --- | --- | --- |
| `deterministic` (default) | Not required, not read | None | $0.00 | Built-in offline fixture |
| `live` (opt-in) | Required | Calls the provider | Real spend | Live model response |

`OPENAI_API_KEY` and `DEMO_MODE` belong in **server-side Streamlit secrets**
(or the process environment) and must **never be committed**.
`.streamlit/secrets.toml` is gitignored; only the `.example` file is tracked.

### Deploying

Deploy deterministic mode first, with an empty Secrets panel, then run the
eight post-deployment smoke checks. Live mode is a separate, optional
deployment that requires a key with a hard spend limit already set on it. Full
steps, secret handling, smoke checks and teardown are in
[`DEPLOYMENT.md`](DEPLOYMENT.md).

| Property | Behaviour |
| --- | --- |
| Deployment target | Streamlit Community Cloud (container alternative documented) |
| Entry point | `demo/app.py` |
| Secrets | Server-side only. The key is never rendered, logged or returned. |
| Uploads | JPG/PNG/WEBP only, ≤ 5 MB, 16 to 6000 px. Type verified by decoding, not by extension. |
| Privacy | EXIF (including GPS) stripped by re-encoding from pixels. **Nothing is persisted.** |
| Usage limits | 3 generations per browser session. |
| Errors | Short human messages. No stack traces, host names or configuration details. |
| Deterministic mode | Runs the whole page offline against the fixture fake, for screenshots and smoke tests. |

**Known limitations.** The session cap is **not a billing control**. Set a hard
spend limit on the key before enabling live mode publicly, and note that a
determined visitor can open new sessions. Deterministic mode returns fixture
copy, not model output, so it establishes nothing about live model quality.
Teardown instructions are in [`DEPLOYMENT.md`](DEPLOYMENT.md).

## 9. Security and privacy

See [`SECURITY.md`](SECURITY.md). Summary:

- `OPENAI_API_KEY` is read from the environment only, never from a CLI
  argument, so it cannot land in a shell history or a process listing. `.env`
  and `.streamlit/secrets.toml` are gitignored.
- Mock mode, the deterministic demo and every test need no credential at all.
- Base64 images, API keys, auth headers and full prompts are **never** written
  to logs. A redaction filter on every handler enforces this, and
  DEBUG-level end-to-end tests covering the pipeline, the benchmark and the demo verify it.
- Run outputs, reviewer data and uploaded images are never committed; CI fails
  the build if any appear in git.
- Reviewer and participant ids are opaque by schema: identifiers containing an
  `@` or a space are rejected, so an email address cannot be stored.
- CI runs a secret scan over the working tree and the full git history.
- In live mode, images and prompts are sent to OpenAI. Review their data-usage
  policy before sending anything confidential.

## 10. Known limitations

- **No live-model quality evidence yet.** The benchmark exists and is gated; it
  has not been run. Until it is, nothing here describes GPT-4o's output quality.
- **No human ratings yet.** The rubric and review tool exist; no listing has
  been scored, so visual accuracy and hallucination rate are unreported.
- **No user study yet.** Protocol and schema exist; no participant has run it.
- **Cost is `unavailable` by default.** `config/pricing.json` ships with `null`
  prices deliberately. Add dated rates from your provider to enable estimation.
- **Synthetic fixtures.** 12 rendered images, not photographs. They test
  whether the system invents attributes; they cannot measure real vision quality.
- **Small dataset.** n=12 is enough to surface systematic behaviour, far too few
  for a confidence interval anyone should act on.
- **Bounded concurrency, no adaptive rate limiting or resume-after-failure.**
- **Single provider.** The transport is injectable, but only OpenAI's
  chat-completions shape is implemented.

## 11. Design decisions and tradeoffs

| Decision | Why | Tradeoff |
| --- | --- | --- |
| Two flags to spend money (`--live` + `--confirm-live`) | One flag is easy to leave in a shell history; two is a decision | Slightly awkward to type on purpose |
| Fail closed when cost cannot be measured | A spend you cannot bound is one you cannot authorise | A run stops on a provider that omits usage data |
| Ship prices as `null` | An invented price is worse than an honest `unavailable` | Cost estimation is off until the owner configures it |
| Withhold p95 below n=20 | A percentile from three points is noise dressed as a statistic | Fewer numbers to show early on |
| `not_verifiable` as a first-class verdict | Most "hallucinations" are unanswerable, not false; conflating them inflates the rate | Reviewers must learn a three-way distinction |
| Allowlist for exports | A denylist forgets the field added next month | Every new published field needs an explicit decision |
| Re-encode uploads from pixels | Guarantees EXIF removal rather than trusting a strip call | Costs a full decode/encode per upload |
| Validate model output twice (parse + quality report) | The parse boundary rejects bad data; the report explains *why* | Some duplicated logic |
| Selective retries by error category | Retrying a 401 wastes money and always fails | Classification needs upkeep as the SDK evolves |
| Inject the transport | Every failure path is testable offline with no key | Slightly more construction code |
| Parametric fixture images | Deterministic, no blobs, no licence questions | Synthetic images can't validate real vision quality |
| Redaction as a logging filter | Also catches third-party records; impossible to forget | Small per-record regex cost |
| Compute quality in Python, never via the model | An LLM grading itself is not a measurement | Only checks mechanical properties, not meaning |
| Strict validation over lenient coercion | A 74-character title should fail loudly, not silently ship | A usable-but-imperfect listing is rejected outright |

## 12. Before and after

This began as a single-file lab script. Both versions are preserved in
[`legacy/`](legacy/) with a detailed comparison in
[`docs/before_after_comparison.md`](docs/before_after_comparison.md).

| | Original | Now |
| --- | --- | --- |
| Structure | One 164-line script | 24-module package, layered |
| Import safety | **Downloaded a dataset and called the API on import** | Every module inert on import (enforced by test) |
| Tests | None | 514 tests, 98.26% coverage |
| Retries | None | Selective, with jittered backoff and `Retry-After` |
| Error handling | One bare `except Exception` returning a string | Typed categories, structured results |
| Output validation | `json.loads()`, anything accepted | Strict Pydantic + deterministic quality report |
| Logging | `print()` | Structured, with enforced redaction |
| Offline use | Impossible | `--mock` runs the full pipeline with no key |
| Live measurement | None | Gated benchmark with usage, cost, latency and budget enforcement |
| Human evaluation | None | Six-dimension rubric + local review tool + claim-level review |
| Impact measurement | None | Baseline-vs-assisted protocol and anonymised schema |
| Public demo | None | Streamlit app with upload validation, EXIF stripping, rate limits |
| CI | None | Lint, tests, coverage gate, demo, evaluation, live-gate assertions, secret scan |

The intermediate refactor is kept at
[`legacy/product_generator_refactored_monolith.py`](legacy/product_generator_refactored_monolith.py),
the original lab write-up at
[`docs/original_lab_report.md`](docs/original_lab_report.md), and the original
error-handling proof artifacts in
[`docs/proof_artifacts/`](docs/proof_artifacts/).

## 13. What this project does and does not prove

**`measured`**: module structure, test suite, coverage, lint status,
deterministic quality checks, offline guarantees, retry classification,
log-redaction behaviour, upload validation, EXIF stripping, and every safety
gate on the live benchmark. Every number in §7.1 comes from a command you can
re-run.

**`illustrative`**: the mock listing content and the token/cost values in the
example output.

**`not_measured`**: live model quality, real latency and cost, human-rated
visual accuracy, hallucination rate, and user or business impact. The machinery
to measure each of these exists and is documented; none has been run.

**`unclaimed`**: revenue, conversion and SEO ranking effects. These require a
real business experiment.

This is a portfolio engineering case study, not a deployed system.

### Summary

Built and evaluated a multimodal AI product-content pipeline that converts
product images and catalogue metadata into validated e-commerce listings. Added
a gated live benchmark with token/cost/latency instrumentation, human review for
visual accuracy and unsupported claims, a task-based impact-study workflow, and
a privacy-conscious public demo. Results are reported with dataset versions,
reviewer counts, and explicit separation between measured and unmeasured
evidence.

## License

MIT. See [`LICENSE`](LICENSE).
