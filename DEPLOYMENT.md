# Deployment

> **Deployment URL: not yet provisioned.**
>
> The demo has been built and **verified locally** (see [Local
> verification](#local-verification-completed)). It has **not** been deployed,
> because this environment has no Streamlit Community Cloud credentials. Nothing
> in this repository shows a public URL, because no public URL exists yet. The
> remaining steps are below and take about ten minutes.

**Target platform:** Streamlit Community Cloud — chosen because the demo is a
single Streamlit app with no database, no background workers and no custom
runtime, and because its secrets are server-side and never reach the browser.
A container alternative is documented at the end.

---

## What gets deployed

| Path | Purpose |
| --- | --- |
| [`demo/app.py`](demo/app.py) | The application. Entry point. |
| [`demo/upload_guard.py`](demo/upload_guard.py) | Upload validation and EXIF stripping. |
| [`demo/requirements.txt`](demo/requirements.txt) | Dependencies Streamlit Cloud installs. |
| [`.streamlit/config.toml`](.streamlit/config.toml) | Server config: 5 MB upload cap, XSRF on, telemetry off. |
| `src/product_generator/` | The pipeline. The demo uses the same code as the CLI. |

The demo **never** contains a key. `.streamlit/secrets.toml` is gitignored;
only [`.streamlit/secrets.toml.example`](.streamlit/secrets.toml.example) is
committed.

---

## Local verification (completed)

Run before deploying. These were executed on 2026-09-02 and passed:

```bash
# 1. Deterministic mode: no key, no network, no cost
DEMO_MODE=deterministic streamlit run demo/app.py --server.port 8555

# 2. Health endpoint
curl -s http://localhost:8555/_stcore/health          # -> ok

# 3. Page loads
curl -s -o page.html -w "%{http_code}\n" http://localhost:8555/   # -> 200

# 4. No key material in the served page source
grep -E 'sk-[A-Za-z0-9_-]{8,}|OPENAI_API_KEY' page.html   # -> no matches
```

Upload rejection, size limits, EXIF stripping, configuration resolution,
credential containment and error safety are covered by
`tests/test_demo_safety.py` (62 tests), which runs in CI. The configuration
tests assert the deterministic default, both sources for `DEMO_MODE`, live mode
without a key, that no secret appears in rendered output or logs, and that
deterministic mode opens no socket.

---

## Deploying to Streamlit Community Cloud

### Prerequisites

- The repository pushed to GitHub.
- A Streamlit Community Cloud account linked to that GitHub account.
- **For live mode only:** an OpenAI API key with a spend limit set on it.

### Where configuration lives

Both settings are **server-side Streamlit secrets**. Neither is ever sent to the
browser, and **neither may be committed to the repository**.

| Name | Required | Purpose |
| --- | --- | --- |
| `DEMO_MODE` | No | `deterministic` (default) or `live`. Omit it entirely for the safe default. |
| `OPENAI_API_KEY` | Only in live mode | The provider credential. Server-side only; never rendered, logged or returned. |

`.streamlit/secrets.toml` is gitignored. Only
[`.streamlit/secrets.toml.example`](.streamlit/secrets.toml.example), which
contains no real value, is committed. Paste real values into the Streamlit Cloud
*Secrets* panel, never into a file under version control.

How `DEMO_MODE` resolves, in order:

1. The **process environment**, if set to a non-blank value.
2. **`st.secrets`**, if the environment does not set it.
3. **`deterministic`** if neither source provides a value.

Whitespace and case are normalised, so `" Live "` and `"LIVE"` both mean `live`.
An unrecognised value is a **configuration error**: the app refuses to start
serving rather than guessing a mode. It never silently falls into live mode.

---

## Deployment A: deterministic (recommended, deploy this first)

The deterministic deployment is the safe default and the one to stand up first.
It **requires no API key, makes no network calls to the provider, and costs
nothing**. Output comes from a built-in offline fixture.

### Steps

1. **Push the repository** to GitHub (public, or private with Streamlit granted
   access).

2. **Create the app** at <https://share.streamlit.io> → *New app*:

   | Field | Value |
   | --- | --- |
   | Repository | `Lucas-Barrios/multimodal-product-listing-generator` |
   | Branch | `main` |
   | Main file path | `demo/app.py` |
   | Python version | 3.11 or later |

3. **Set no secrets at all.** Leave the *Secrets* panel empty. With no
   `DEMO_MODE` and no `OPENAI_API_KEY`, the app resolves to `deterministic` by
   default.

   Optionally, to state the mode explicitly rather than relying on the default,
   add only:

   ```toml
   DEMO_MODE = "deterministic"
   ```

   Do **not** add `OPENAI_API_KEY` for a deterministic deployment. It is not
   read in this mode, and a key that is not present cannot be leaked or billed.

4. **Deploy** and wait for the build.

5. **Run the eight smoke checks** below. Check 4 will return a listing produced
   from the offline fixture.

---

## Deployment B: live (optional, opt-in, costs money)

**Only do this if you intend to pay for traffic from anyone who finds the URL.**
Live mode sends every upload and prompt to the model provider. Deploy and verify
deterministic mode first.

### Prerequisites

- A working deterministic deployment that has passed all eight smoke checks.
- An OpenAI API key **with a hard spend limit already set on it** in the
  provider dashboard.

### Steps

1. **Set a hard spend limit on the key** in your provider's dashboard. Do this
   before the key ever reaches the Secrets panel.

2. **Add both secrets** in *Advanced settings → Secrets*. Paste **only** these
   names with your own values, and never commit them:

   ```toml
   DEMO_MODE = "live"
   OPENAI_API_KEY = "sk-..."
   ```

   Live mode requires **both**. If `DEMO_MODE = "live"` is set without a key,
   the app does not fall back to deterministic output and does not crash: it
   reports that live generation is not configured and generates nothing.

3. **Reboot the app** so the new secrets are picked up.

4. **Re-run all eight smoke checks**, paying particular attention to checks 6
   and 8 — the ones that assert no key material reaches the browser and that
   failures stay free of stack traces and configuration details.

5. **To revert to deterministic**, set `DEMO_MODE = "deterministic"`, **remove
   `OPENAI_API_KEY` from the Secrets panel**, and reboot. Removing the app alone
   does not invalidate the key — revoke it in the provider dashboard.

---

## Post-deployment smoke test

Run every check. **Do not add the URL to any documentation until all eight
pass.** Replace `$URL` with the deployed address.

```bash
URL=https://<your-app>.streamlit.app
```

| # | Check | How | Pass condition |
| --- | --- | --- | --- |
| 1 | The public URL loads | `curl -s -o /dev/null -w "%{http_code}" $URL` | `200` |
| 1b | Health endpoint | `curl -s $URL/_stcore/health` | `ok` |
| 2 | Rejects invalid file types | Upload a `.pdf` or a text file renamed `.png` | A clear error; no generation |
| 3 | Rejects oversized files | Upload a file over 5 MB | Refused at the server boundary |
| 4 | Completes one generation | Upload a small JPG, fill the fields, generate | A listing is returned |
| 5 | Response is schema-valid | Download the JSON; check `title`, `description`, `features`, `keywords` | Deterministic checks all pass in the UI |
| 6 | No key in client code | `curl -s $URL \| grep -E 'sk-\|OPENAI_API_KEY'` and check DevTools → Network | No matches |
| 7 | No unexpected persistence | Reload; open in a private window | Previous upload is gone |
| 8 | Failure messages are safe | Trigger an error (e.g. a corrupt image) | A short human message; **no stack trace, no host names, no key** |

Record the date and the result. Only then add the URL to `README.md` and
replace the banner at the top of this file.

---

## Resource and cost expectations

**All figures below are `estimate` or `unverified`, not measured.** No
deployment has run, so no usage data exists.

| Item | Expectation | Label |
| --- | --- | --- |
| Streamlit Community Cloud hosting | Free tier; 1 GB RAM per app | `unverified` — per Streamlit's published limits |
| Cold start | A few seconds after idle sleep | `unverified` |
| Cost in `deterministic` mode | **$0.00** — no API call is made | `measured` (verified locally: the offline fake is used) |
| Cost in `live` mode | One vision request per generation, capped at 3 per browser session | `unavailable` — no price is configured in `config/pricing.json`, so per-request cost cannot be stated |

**Before enabling `live` mode on a public URL**, set a hard spend limit on the
API key in your provider's dashboard. The in-app cap is 3 generations per
browser session; it is not a billing control, and a determined visitor can open
new sessions.

---

## Teardown

1. **Delete the app** at <https://share.streamlit.io> → app menu → *Delete*.
   This stops all serving immediately.
2. **Revoke the API key** in your provider's dashboard (live deployments only).
   Deleting the app does not invalidate the key.
3. **Remove the secrets** from any Streamlit Cloud settings you kept.
4. **Remove the URL** from `README.md` and restore the
   `deployment URL: not yet provisioned` banner at the top of this file.
5. Confirm: `curl -s -o /dev/null -w "%{http_code}" $URL` → `404` or a
   connection failure.

---

## Alternative: container deployment

If you would rather host it yourself:

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY demo/requirements.txt ./demo/requirements.txt
RUN pip install --no-cache-dir -r demo/requirements.txt
COPY src/ ./src/
COPY demo/ ./demo/
COPY fixtures/ ./fixtures/
COPY config/ ./config/
COPY .streamlit/config.toml ./.streamlit/config.toml
ENV PYTHONPATH=/app/src DEMO_MODE=deterministic
EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8501/_stcore/health')"
CMD ["streamlit", "run", "demo/app.py", "--server.port=8501", "--server.address=0.0.0.0"]
```

```bash
docker build -t product-generator-demo .
# Pass the key by environment at run time -- never bake it into the image.
docker run --rm -p 8501:8501 -e DEMO_MODE=deterministic product-generator-demo
```

The same eight smoke-test checks apply.

---

## Deployment blocker (current)

**Status: `blocked_by_deployment_access`.**

No Streamlit Community Cloud account or deployment token is available in this
environment, and the repository has not been pushed to a GitHub remote that
Streamlit can read. Both are actions only the repository owner can take.

Everything that does not require those credentials is done: the app is built,
its dependencies pinned, its server configuration written, its secrets template
committed without a secret, and the app verified running locally with a passing
health check and a clean page source.

**Remaining manual steps:** steps 1 through 5 under
[Deployment A: deterministic](#deployment-a-deterministic-recommended-deploy-this-first),
followed by the eight smoke-test checks. Live mode
([Deployment B](#deployment-b-live-optional-opt-in-costs-money)) is optional and
should be attempted only after deterministic mode passes all eight.

No deployment URL is recorded anywhere in this repository, because none exists
yet. Do not add one to `README.md` until it has been deployed and has passed
every check above.
