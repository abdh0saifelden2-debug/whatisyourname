# Security Policy

## Reporting a vulnerability

Report suspected vulnerabilities privately — do **not** open a public issue.

Include, as far as you can:

- the affected module or entry point,
- reproduction steps or the input that triggers it,
- the impact you believe it has,
- whether any credential or real financial data is exposed.

## What this project handles

Operator 1 is a local analysis tool. It is worth being explicit about the trust
boundaries, because that determines what counts as a vulnerability:

| Asset | Where it lives | Notes |
|---|---|---|
| LLM and exchange API keys | `.env` (git-ignored), or Kaggle secrets | Never committed; `.env.example` documents the names only |
| Kaggle credentials | `~/.kaggle/kaggle.json`, `kaggle.env` (git-ignored) | Used by `operator1/monitoring/kaggle_runner.py` |
| Fetched market data | `cache/` (git-ignored) | Public filings and prices |
| Run telemetry | `cache/run_state/` | Local only |

### In scope

- Credential leakage into logs, reports, git history, or the Kaggle dataset bundle.
- Path traversal or arbitrary file write from a remote filing payload.
- Code execution triggered by parsing a downloaded filing (PDF/XBRL/HTML/ZIP).
- Server-side request forgery through a wrapper's URL construction.
- Prompt injection that causes an LLM call to write outside its intended output.

### Out of scope

- The pipeline producing an inaccurate forecast. That is a modelling question, not
  a security issue — see `plans/ARCHITECTURE-THEORY-AND-ROOT-PROBLEM.md`.
- A market wrapper failing because the exchange changed its site or blocked the
  client. Report those as normal bugs.
- The dashboard binding to `127.0.0.1` by default. If you expose it publicly, put
  it behind a reverse proxy with authentication — it has no auth layer of its own.

## Hardening notes for operators

- Keep `OP1_HOST=127.0.0.1` unless you have a proxy in front of the dashboard.
- `.env` is git-ignored by exact name; do not rename it to something tracked.
- The Kaggle runner bundles the repo into a private dataset. It excludes `.git`,
  `cache/` and `.env` — verify `_IGNORE_DIRS` in
  `operator1/monitoring/kaggle_runner.py` if you add a new secrets file.
