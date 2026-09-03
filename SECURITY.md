# Security Policy

## Reporting a vulnerability

This is a portfolio/engineering case-study repository, not a production
service. If you find a security issue, please open a GitHub issue describing
the problem, or contact the maintainer directly for anything you believe should
not be disclosed publicly first. There is no formal SLA; expect a best-effort
response.

Please do **not** include real API keys, customer data, or other live secrets
in an issue report.

## Handling credentials

- The only secret this project uses is `OPENAI_API_KEY`.
- It is read from the environment (or a local `.env`) and never hard-coded.
- `.env` is gitignored; `.env.example` contains a placeholder only.
- `python -m product_generator --mock` requires **no** credentials and makes no
  network calls, so the project can be reviewed and tested without a key.
- CI sets `OPENAI_API_KEY` to an empty string and never uses a real provider
  credential.

If you believe a key has been exposed, rotate it immediately at
<https://platform.openai.com/api-keys>. Rotation is the fix; removing the file
is not sufficient on its own.

## What the logs do and do not contain

The pipeline sends base64-encoded images to a vision model. The logging layer
([`logging_utils.py`](src/product_generator/logging_utils.py)) enforces that
this never reaches disk:

| Never logged | Logged instead |
| --- | --- |
| Base64 image payloads | Image byte count and part count |
| Full prompt text | Prompt character count |
| API keys (`sk-…`) | A four-character prefix, then `[REDACTED]` |
| `Authorization` headers | `[REDACTED]` |
| Raw model responses | Status, attempts, latency, token usage, cost |

Redaction is applied by a `logging.Filter` installed on every handler, so it
also covers records emitted by third-party libraries. This is verified by
`tests/test_logging_safety.py`, which runs a full pipeline at `DEBUG` level and
asserts the resulting log file contains no image payload and no prompt body.

## Data handling notes

- Product images and metadata come from a public HuggingFace dataset; no
  personal data is processed.
- In live mode, images and prompts are transmitted to OpenAI. Review OpenAI's
  data-usage policy before sending anything confidential.
- Generated output is written to `outputs/`, which is gitignored. Committed
  example artifacts live in `fixtures/` and contain no sensitive material.

## Dependency and supply-chain notes

- Runtime dependencies are declared with version ranges in `pyproject.toml`.
- GitHub Actions are pinned to full commit SHAs.
- CI runs a secret scan across the working tree and full git history on every
  push and pull request.
