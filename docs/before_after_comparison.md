# Before and After Comparison

This document records the project's two refactoring stages.

- **Stage 1** (below): the original lab script -> a single refactored module.
- **Stage 2** ([jump to it](#stage-2-monolith-to-package)): that module -> the
  tested `src/product_generator/` package that exists today.

Both earlier versions are preserved in [`legacy/`](../legacy/):

| File | What it is |
| --- | --- |
| [`product_generator_original.py`](../legacy/product_generator_original.py) | The original lab script. Its module-level execution is now guarded behind `__main__` so importing it is safe; the code is otherwise verbatim. |
| [`product_generator_refactored_monolith.py`](../legacy/product_generator_refactored_monolith.py) | The Stage 1 result: one 1,129-line module. |
| [`openai_wrapper.py`](../legacy/openai_wrapper.py) | An early standalone extraction of the API wrapper. |

## Stage 1 - original script to refactored module

This section compares `product_generator_original.py` with the Stage 1 module
(now at `legacy/product_generator_refactored_monolith.py`).

## High-Level Summary

The original version was a compact script that loaded environment variables, initialized the OpenAI client, downloaded the dataset, generated listings, saved results, and ran the batch process directly at import time. The refactored version keeps the same core workflow but separates it into focused functions and classes, adds validation with Pydantic models, wraps OpenAI calls in a reusable API wrapper with retries, improves error handling, and writes an audit trail to `product_generator.log`.

## Main Changes

| Area | Before | After |
| --- | --- | --- |
| Script execution | Ran immediately at the bottom of the file with `results = process_multiple_products(...)`. | Uses `main()` and `if __name__ == "__main__":`, so the file can be imported and tested safely. |
| Configuration | Hardcoded values were scattered through the code, such as model, dataset split, output path, delay, and token limit. | Constants define dataset name, split, model, price, token limit, retry settings, delay, output path, and log path. |
| Product validation | Product fields were accessed directly from the dataset row with no schema validation. | `ProductData` validates required product fields and expected field aliases. |
| API response validation | The response was parsed with `json.loads()` but not checked for required listing fields. | `ProductListing` validates `title`, `description`, `features`, and `keywords`. |
| API calls | OpenAI API logic lived inside `generate_product_listing()`. | `OpenAIWrapper` handles API calls, retries, exponential backoff, standardized success/error responses, and logging. |
| Error handling | A broad `except Exception` returned only `{"status": "error", "error": str(e)}`. | Specific error handlers show function name, error type, location, message, and helpful suggestions. |
| Response parsing | Markdown fence cleanup and JSON parsing were embedded in the API generation function. | `extract_json_from_text()`, `get_response_text()`, `parse_api_response()`, and `validate_listing_data()` handle response processing separately. |
| File operations | Saving output JSON was embedded in `process_multiple_products()`. | `load_json_file()`, `save_json_file()`, and `save_results()` isolate file operations. |
| Batch processing | `process_multiple_products()` handled progress printing, API calls, formatting, delays, saving, and summary reporting. | Batch work is split into row selection, single-product processing, result formatting, saving, summary reporting, and printed progress helpers. |
| Logging | No persistent log file existed. | Logging writes key operations, successes, retries, and failures to `product_generator.log`. |
| Testability | Importing the file triggered dataset loading and API processing. | Helpers, validation, parsing, API wrapper behavior, and batch flow can be tested with fake clients without calling the real API. |

## Function Structure

The original code had only a few functions:

- `encode_image()`
- `create_product_listing_prompt()`
- `generate_product_listing()`
- `process_multiple_products()`

The refactored code expands the structure into focused responsibilities:

- Validation: `ProductData`, `ProductListing`, `validate_product_data()`, `validate_listing_data()`
- File I/O: `load_json_file()`, `save_json_file()`, `save_results()`
- Prompt and message creation: `create_product_prompt()`, `create_messages()`, `build_product_messages()`
- API handling: `OpenAIWrapper`, `call_listing_api()`, `generate_listing_for_product()`
- Response handling: `extract_json_from_text()`, `get_response_text()`, `parse_api_response()`
- Processing: `process_product()`, `process_product_row()`, `process_multiple_products()`, `run_product_batch()`
- Reporting and logging: `print_error()`, print helpers, and module-level logging

## Behavior Preserved

The refactored version still performs the same main task: it loads product data, sends product images and metadata to OpenAI, parses the returned listing, formats the result with product metadata, and saves the final JSON output. The output structure remains compatible with the original success/error format, including fields like `id`, `product_name`, `category`, `status`, `listing`, and `error`.

## Improvements Added

- Safer imports because the script no longer runs automatically when imported.
- Clearer product and listing schemas through Pydantic.
- Better separation between loading, validation, API calls, parsing, processing, and saving.
- More useful error messages that identify where failures happen.
- Retry logic with exponential backoff for API calls.
- Standardized API wrapper responses.
- Persistent logging for debugging and monitoring.
- Easier testing with fake OpenAI-compatible clients.

## Main Challenge

The main challenge was separating responsibilities without breaking the original behavior. The original script mixed several concerns together, especially inside `generate_product_listing()` and `process_multiple_products()`, so the refactor had to preserve the same output shape while moving API calls, validation, parsing, formatting, file operations, and progress reporting into separate pieces.

## Takeaways

This refactor showed that clean structure makes debugging and testing much easier. Small, focused functions are easier to reason about than one large workflow, validation catches bad data earlier, contextual errors make failures faster to diagnose, and an API wrapper makes external service calls more reliable and reusable. The process also showed the value of testing with fake clients so the core behavior can be verified without spending API calls or depending on network availability.


---

## Stage 2 - monolith to package

Stage 1 fixed the structure of the code but left real engineering problems.
Stage 2 addressed them.

### What was still wrong after Stage 1

| Problem | Evidence in the Stage 1 module | Consequence |
| --- | --- | --- |
| Retries were indiscriminate | `except Exception` inside the retry loop | A 401 or an unknown model name was retried 3 times, always failing, wasting time and money |
| Debug logging leaked image payloads | `logger.debug("OpenAI request messages: %s", messages)` | Enabling `DEBUG` would write megabytes of base64 image data to `product_generator.log` |
| Quality requirements were stated but not enforced | The prompt asked for a 60-char title; `ProductListing` only checked `title: str` | A 74-character title validated cleanly and shipped |
| One 1,129-line module | Everything from dataset loading to `print()` in one file | Hard to navigate; presentation and business logic entangled |
| Duplicate wrapper | `openai_wrapper.py` was a stale copy of the in-file `OpenAIWrapper` | Two implementations could drift apart |
| No tests | No test files existed | Every change was unverified |
| Untestable without a key | `create_openai_client()` required `OPENAI_API_KEY` | The project could not be run or reviewed without spending money |

### What Stage 2 changed

The "Stage 2" column describes the package as it stands today. Test and
coverage figures are from the verified baseline of 2026-09-03 (514 tests,
98.26% coverage); re-run `pytest --cov` for the current numbers.

| Area | Stage 1 | Stage 2 |
| --- | --- | --- |
| Structure | One module, 1,129 lines | 24 modules with a dependency rule: `models`/`prompts`/`parsing`/`quality` are pure, `openai_client` owns transport, `pipeline` orchestrates, `cli` owns output |
| Retry policy | Retry every exception | `classify_error()` maps failures to categories; only rate limits, timeouts, connection errors and 5xx are retried |
| Backoff | `backoff * 2**(n-1)`, no jitter, no cap | Exponential with full jitter, capped at 30s, honours `Retry-After` |
| Output contract | Types only | Title <= 60 chars, description 150-200 words, 5-7 features, 10-15 distinct keywords, `extra="forbid"` |
| Quality measurement | None | `quality.py` computes every derived value in Python and emits a report |
| Log safety | Debug logged full messages | `RedactingFilter` on every handler strips base64, keys and auth headers; only counts and sizes are logged |
| Offline execution | Not possible | `--mock` runs the full pipeline with a deterministic fake client, no key, no sockets |
| CLI | Edit constants in the file | `argparse` with validated options and meaningful exit codes |
| Configuration | Module-level constants | `PipelineConfig` dataclass, CLI-driven |
| Tests | None | 514 tests, 98.26% coverage, including tests that fail if a socket opens or an import has side effects |
| Packaging | `requirements.txt` freeze of 51 pinned packages | `pyproject.toml` with 4 runtime dependencies and optional `dev`/`dataset` extras |
| CI | None | Lint, format check, tests, coverage gate, offline demo, evaluation, secret scan |

### Behaviour deliberately changed

Stage 1 preserved the original behaviour. Stage 2 did not, in three places:

1. **Non-conforming listings are now rejected.** Previously any well-formed
   JSON was accepted. A listing that violates the length or count rules now
   raises `ParseError` and is recorded as a failure. This is the point of the
   change: the requirements were always in the prompt, but nothing enforced
   them.
2. **Permanent failures fail immediately** rather than after three attempts.
3. **The output record gained `quality` and `api` sections.** The `id`,
   `product_name`, `category`, `status` and `listing` fields are unchanged, so
   existing consumers of those keys still work.
