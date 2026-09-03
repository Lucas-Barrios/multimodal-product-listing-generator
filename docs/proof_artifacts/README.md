# Historical proof artifacts

These files are preserved from the original lab submission. They were produced
by the pre-package implementation (now in [`legacy/`](../../legacy/)) and are
kept so the project's error-handling history stays reviewable.

| File | Shows |
| --- | --- |
| `valid_data_success_output.md` / `valid_product_listings.json` | A successful run and its saved output |
| `invalid_data_error_output.md` / `_summary.json` | Contextual error output for invalid product data |
| `missing_file_error_output.md` / `_summary.json` | Contextual error output for a missing file |
| `api_error_output.md` / `_summary.json` | Contextual error output for an API failure |

**These are historical.** They do not reflect the current output format, which
adds `quality` and `api` sections to every record — see the example in the
[README](../../README.md#6-example). Current runs write to `outputs/`, which is
gitignored.
