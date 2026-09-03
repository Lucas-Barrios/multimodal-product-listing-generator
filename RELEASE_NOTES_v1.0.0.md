# v1.0.0 — Portfolio-ready multimodal AI pipeline

## Highlights

- Modular Python package with a single canonical entry point
  (`python -m product_generator`).
- Deterministic offline mock mode with no credentials or network access.
- Structured product-input and generated-listing validation with Pydantic v2.
- Selective retry handling for transient API failures, with exponential backoff
  and full jitter; authentication and bad-request failures are never retried.
- Safe logging with protection against image-payload and API-key leakage,
  verified by a DEBUG-level end-to-end test.
- Import-safety and failure-path tests.
- Human-review and live-benchmark infrastructure with explicit
  `not_measured` states.
- Deployment-ready local demonstration.

## Verification

All checks below were run offline on 2026-09-03 against commit `c29ede5`
plus the uncommitted working tree, on Python 3.13.9 (macOS).

> These figures are a point-in-time record of the v1.0.0 release and are not
> updated as the project moves on. Later commits added tests: the suite stands
> at 514 tests at the current HEAD, at the same 98.26% coverage. See the README
> for the current baseline.

- Ruff linting (`ruff check .`): passed, all checks passed.
- Ruff formatting (`ruff format --check .`): passed, 71 files already formatted.
- Full offline test suite: **474 passed**.
- Coverage result: **98.26%** (statement + branch, 2022 statements, 28 missed),
  against a CI-enforced 90% floor.
- Offline mock demo (`python -m product_generator --mock`): passed,
  3/3 products successful, 3/3 quality checks passed.
- Deterministic evaluation (`python -m product_generator.evaluation`): passed,
  pass rate 1.0.
- Live-benchmark dry run: refused to send any request and required no API key.
- Secret scan: re-verified clean on both the working tree and the full Git
  history. The only `sk-` matches are documentation placeholders
  (`.env.example`, `.streamlit/secrets.toml.example`, `DEPLOYMENT.md`).
- No live API calls were made at any point during this release preparation.

## Evidence boundary

This release does not claim live model quality, human ratings, hallucination
rate, user impact, business impact, or a public deployment. None of those were
measured, and the repository reports them as `not_measured` rather than
estimating them.

Specifically:

- The mock mode's operational metrics (latency, tokens, cost) describe the
  offline harness and are **not** live API performance.
- The deterministic quality checks are fully valid for what they test: that the
  validation layer accepts conforming output and computes derived values
  correctly. They do not measure the commercial quality of model output.
- Human review and impact-study infrastructure exists and is executable, but
  has been run with **0 participants**.
- The public demo is built and verified locally. It has **not** been deployed;
  no deployment URL exists.

## Coverage badge policy

The README coverage badge is static and updated by hand when the baseline
changes, because no external coverage service is configured for this
repository. It records the value above. CI independently enforces a 90%
minimum on every push and pull request, so the badge cannot silently overstate
an unenforced number.
