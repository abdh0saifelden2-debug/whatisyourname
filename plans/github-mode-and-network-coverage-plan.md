# GitHub Actions mode — the plan, and what the wrappers review tells us about the 75 skips

*Written 2026-12-12. Kaggle is switched off by user decision. Source for the
wrapper facts: `plans/wrappers-status-review.md` (read in full), plus the green CI
run `48909728960`.*

---

## PART 1 — Kaggle off, and what "off" means precisely

| Where | Change |
|---|---|
| `DashboardState.execution_mode` | default is now **`github`**, not `local` |
| The "Where to run" radio | **two** options: Local, GitHub Actions. Kaggle removed |
| The Health-tab switch | `Kaggle Mode (disabled)` and `Run Kaggle Check` are both `set_enabled(False)` |
| The Kaggle dispatch branch | **refuses** with a notification instead of starting a run |

**The code is kept, not deleted**, deliberately:
- `kaggle_runner.py` / `kaggle_tests.py` still hold the model-probe path that
  genuinely worked (`26 models, 0 failures` on Kaggle hardware, per
  `kaggle-mode-and-repo-cleanup.md` PART 10), and the only place `torch` exists.
- Deleting it would discard a working capability to express a preference. The
  refusal in the dispatch branch is what enforces the decision, and it says why.

The refusal matters because the failure mode was silent: a Kaggle run would sit
`QUEUED` forever and look like a hang rather than a disabled feature.

---

## PART 2 — The 75 skipped tests, identified

They are **not** a random subset. They are exactly the `@pytest.mark.network`
tests, skipped by `tests/conftest.py` unless `-m network` or `--run-network`:

| File | What it probes |
|---|---|
| `tests/test_wrapper_smoke.py` | LIVE exchange/macro endpoints |
| `tests/test_wrapper_us.py` | LIVE SEC endpoints |
| `tests/test_ohlcv_baostock.py` | LIVE baostock OHLCV |

So the green badge means: **the offline contract holds.** It does **not** mean any
data source is reachable.

---

## PART 3 — What the wrappers review actually says (this changes the plan)

Credentials are **optional for most markets** — 20 of 25 need no key. Only UK
(Companies House), Japan (J-Quants), Korea (DART) need one. So a network job can
cover most wrappers with no secrets at all.

### The wrapper facts, grouped by what they imply for CI

**(a) Native, no LLM, no key — a network test here is cheap and meaningful:**

| Market | Source |
|---|---|
| US `us_sec_edgar` | edgartools XBRL (email User-Agent only) |
| EU/FR/DE/NL/ES/IT/SE (`*_esef`) | XBRL JSON from filings.xbrl.org |
| BR `br_cvm` | CVM ZIP archives, `DT_RECEB` PIT dates |
| MX `mx_bmv` | BMV XBRL JSON (5,817 ZIPs, 244 issuers) |
| SA `sa_tadawul` | XBRL HTML via `curl_cffi` TLS impersonation |
| CH `ch_six` | SIX FQS ref.json + historic CSV |
| CN `cn_sse` | akshare/Sina |
| IN `in_bse` | BSE FinancialResult API |
| HK `hk_hkex` | akshare/EastMoney |
| KR `kr_dart` | dart-fss (needs key) |

**(b) Discovery + PDF, LLM primary with a no-LLM fallback:**
AU, CA, SG, ZA, AE. The review states the fallback is
`fuzzy_pdf_parser` (camelot + pdfplumber + fuzzy match, *~98% claimed*), so these
are testable without an LLM key.

**(c) The review's own warning, and it is the important one:**

> "The statuses below are a *point-in-time snapshot* from live probes... Exchange
> sites change, add WAFs and rate-limit without notice, so a wrapper marked
> WORKING can fail tomorrow... **Re-measure before trusting any specific row.**"

That is precisely why a network job must exist rather than a static table.

### Known-broken rows inside the review (so a network job must not assert these are fine)

| Market | State as documented |
|---|---|
| **ZA `za_jse`** | `get_holders()` **0**, `get_holder_history()` **0** — "Needs MasterID resolution fix" |
| **DE `de_esef`** | 0 filings on filings.xbrl.org; falls back to Bundesanzeiger + **ONNX captcha solver** |
| **CL `cl_cmf`** | CMF endpoints all 404; uses **US ADR fallback** |
| **CH `ch_six`** | only wrapper still using **yfinance for holders** |
| **SG `sg_sgx`** | holder parsing fixed twice (27 garbage → 20 legit) — fragile |
| **HK** | three akshare functions had been *removed* upstream; rewritten to raw HKEX |

A network suite must **report** these, not assert success.

---

## PART 4 — The plan (what to change, and the ripple, checked)

### Change 1 — a separate, non-blocking network workflow

**New file:** `.github/workflows/network.yml`

```yaml
on:
  schedule: [{cron: "0 3 * * 1"}]   # weekly, Monday 03:00 UTC
  workflow_dispatch:
```

Why a separate workflow and not the same job:

| Reasoning | Detail |
|---|---|
| Push CI must stay deterministic | A flaky exchange endpoint failing on a push is noise, not a regression |
| The review says sites change without notice | So the *right* cadence is periodic, not per-commit |
| GitHub's own limits allow it | Public repo = free minutes; scheduled runs are normal use |
| `conftest.py` already has the gate | `-m network` selects exactly these 75 |

**Ripple, checked:**
- `pyproject.toml` `addopts` does **not** deselect network tests; the conftest hook
  does. So `-m network` is the correct switch — verified by reading
  `pytest_collection_modifyitems`.
- The workflow must **not** use `-x`; one dead endpoint would hide the rest.
- Per-market parametrisation means one broken market does not abort the run.

### Change 2 — make network failures *informative*, not pass/fail

The review's own advice is "re-measure before trusting any row". So the job should
produce a **coverage table**, not a single green tick:

- run `python -m operator1.monitoring.health_check --quick` (fast reachability),
- then `--json` for machine-readable output,
- upload that JSON as an artifact,
- and let the pytest run be `continue-on-error: true` for the known-broken rows.

Otherwise the job fails every week for reasons the review already documents
(ZA holders, DE captcha, CL 404) and gets ignored — the classic dead dashboard.

### Change 3 — state the coverage boundary where people will see it

`tests/conftest.py` already documents the gate. What is missing is that the
**green CI badge does not cover live sources**. That belongs in the plan and in
the workflow name: `Network probes (informational)` rather than `Tests`.

### Explicitly NOT doing

| Item | Why not |
|---|---|
| Un-skipping network tests in the push workflow | Turns a deterministic gate into a flaky one |
| Asserting ZA/DE/CL holdings work | The review documents them as broken; asserting would produce a permanently red job |
| Adding the ONNX captcha solver to CI | Solving a CAPTCHA in CI is both fragile and the wrong place for it |
| Deleting Kaggle code | Loses the working model-probe path (see PART 1) |
| Requiring API keys for the network job | 20 of 25 markets need none; keys would exclude the majority |

---

## PART 5 — The honest position on "is it good enough"

Unchanged by Kaggle being switched off. Three gaps, in order:

1. **Live data is unverified.** 75 tests are skipped, so no exchange is exercised
   by the green badge. Change 1 above addresses this *as information*, not as a
   guarantee, because the review itself says these endpoints change without notice.
2. **The review's broken rows are real.** ZA holders return 0; CL is an ADR
   fallback; DE needs a CAPTCHA solver; CH holders use yfinance. None of that is
   fixed by CI — it is documented, and a periodic probe would keep it honest.
3. **Kaggle is off, so the GPU-only models run nowhere.** `fit_lstm` and
   `fit_transformer` need `torch`; the probe ran them on Kaggle hardware and they
   worked (26/26). With Kaggle off, they fall back on the laptop. That is an
   accepted trade, not a solved problem — worth stating because it is the one
   capability that was lost.

**Bottom line:** trust the offline logic (2,319 tests, reproducibly verified), treat
live coverage as *periodically sampled*, and accept that GPU models are currently
dormant.

---

## PART 6 — CORRECTION: merging WAS required for `workflow_dispatch`

I told the user twice that merging the PR was optional. **That was wrong**, and the
failure was concrete:

```
$ gh workflow run network.yml
HTTP 404: workflow network.yml not found on the default branch
```

Measured cause:

| Fact | Value |
|---|---|
| `origin/main` workflows before merge | **only** `.github/workflows/integration-tests.yml` |
| Workflows on the feature branch | `tests.yml`, `pipeline.yml`, `network.yml` |
| `origin/main` vs branch | 113 commits behind, 0 ahead |

GitHub resolves `workflow_dispatch` and `schedule` against the **default branch**.
So:

| Trigger | Needs the workflow on the default branch? | Verified |
|---|---|---|
| `push`, `pull_request` | **No** — fires on any branch | `Tests` ran on the branch and passed |
| `workflow_dispatch` | **Yes** | `404` before merge, **works** after |
| `schedule` (cron) | **Yes** | same rule |

So my earlier claim was half right: push CI never needed a merge, but the
on-demand "run it now" path — which is exactly what the dashboard's GitHub mode
calls — did. The merge was performed and is now verified:

```
$ gh pr merge 1 --merge          -> ok
main -> f938cdb "Merge pull request #1"
$ git ls-tree origin/main .github/workflows/
  network.yml  pipeline.yml  tests.yml
$ gh workflow run network.yml
  https://github.com/.../actions/runs/48961521437   <- was 404 before
```

Pre-merge gates that were satisfied: both checks `pass` (18m04s, 16m57s),
ruff clean on 514 files, 113 commits ahead / 0 behind.
