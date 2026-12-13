# Plan: make `n_real_obs` gate model metrics (Qlib adoption item 1)

*2026-12-12. Status: PLAN — not implemented. Every statement marked **[V]** was
verified in this session with the command result shown; **[D]** is a design
decision with its reason.*

---

## PART 0 — Why this, and why now

`prediction_ledger.py` already computes `n_real_obs`: how many *genuine* data
points back a series, as opposed to how many rows the frame has. A quarterly
filing interpolated to daily puts **63 rows behind every real datapoint**
(`ARCHITECTURE-THEORY-AND-ROOT-PROBLEM.md` §2.2), so a metric computed over rows
measures the interpolation, not the business.

**The value is computed and never consumed.** **[V]**

```
grep -rn 'n_real_obs' operator1/models/ operator1/analysis/ operator1/report/
(no output)
```

The only readers are inside `prediction_ledger.py`, where `summarise()` uses it
to *label* a bucket (`by_n_real_obs`: `0-19 (too small for model metrics)`,
`20-99`, `100+`) while still computing MAE/coverage/hit-rate over **every**
record in that bucket. The label says "too small for model metrics" and the
metrics are printed anyway.

Qlib's precedent is concrete: `processor.DropnaLabel.is_for_infer()` returns
`False` with the reason *"the samples are dropped according to label"* — the
library encodes "this statistic is not valid here" as a **type-level** answer
rather than a footnote. This plan adopts that principle for sample support.

---

## PART 1 — The defect, measured

### 1.1 Current behaviour of `_bucket` **[V]**

`_bucket(rows)` (`prediction_ledger.py:649`) computes five metric families over
every row it is given, and `summarise()` calls it once per stratum:
`overall`, `by_horizon[.]`, `by_model_used[.]`, `by_n_real_obs[.]`.

So a `current_ratio` forecast backed by **6 distinct filing values** contributes
to `overall.mae` exactly as a `close` forecast backed by 504 does.

### 1.2 The threshold is the repo's own, not mine **[V]**

`summarise()` already hardcodes the boundary it does not enforce:

```python
elif n_real_i < 20:
    label = "0-19 (too small for model metrics)"
```

`20` is therefore the project's stated minimum. The constant below makes the
label and the gate read the same number so they cannot drift.

### 1.3 The committed ledger cannot be repaired — and that is a finding **[V]**

The ledger `cache/prediction_ledger.jsonl` holds 114 records (11 scored), all
from one run, and **every record reports `n_real_obs = 0,
method = "empty"`, including `close`**:

```
close        h=1d   n_real=0  method=empty
records: 114   scored: 11   method distribution: {'empty': 114}
```

Cause, established from the record and from git **[V]**:

- the record carries `n_rows = 0`, and `build_records` derives `n_rows` from
  `len(cache)`;
- those records are dated `2026-12-07T10:51`, while the commit that passes
  `cache=cache` into `build_records` is later (`84886b0`, `2026-12-07 13:53`).

So the estimator is **not** broken — it was never given the cache. Proof by
direct call **[V]**:

```
with cache    : [('close', 504, 'ohlcv')]
without cache : [('close', 0, 'empty')]
```

**A backfill is impossible for these records** **[V]**: the daily cache for
`ca_sedar:AAPL:2024-12-31` is no longer on disk — `find cache -name '*.parquet'`
returns only `cache/mf/M_cache.parquet` (a monthly resampled cache), and
`estimate_n_real_obs` needs the daily series.

Consequence: this plan **gates** rather than repairs. The legacy records will
report as unsupported, which is the true answer — we genuinely do not know their
support any more. Future runs are unaffected: both production call sites pass
`cache` **[V]** (`main.py:3976`, `backtest_runner.py:2668`).

### 1.4 Why "0 / empty" must not be read as "measured zero"

`estimate_n_real_obs` returns `(0, "empty")` in two different situations:

- the column is genuinely absent or unpopulated;
- the record predates cache capture and carries no evidence either way.

The gate treats both as unsupported, which is correct. But the report should
distinguish them, so a reader is never told "your series had zero real
observations" when the truth is "we no longer hold the data to measure it".

---

## PART 2 — Every file that changes, and exactly how

### 2.1 `operator1/monitoring/prediction_ledger.py` — the gate

**(a) New module constant:**

```python
# Minimum *real* observations (not rows) before a model or interval metric is
# reported. Matches the boundary summarise() already labels as too small.
MIN_REAL_OBS: int = 20
```

**(b) `_real_n(rec) -> int | None`** — *new helper.*
Returns the integer `n_real_obs`, or `None` when absent/non-numeric. `None`
must stay distinct from `0`: absence is "unknown", zero is "measured and empty".

**(c) `_support_state(rec) -> str`** — *new helper* returning one of
`"measured"`, `"insufficient"`, `"unknown"`:

- `"unknown"` — `n_real_obs` is `None` **or** `n_real_obs_method == "empty"`
  with `n_rows == 0` (the legacy-record signature from §1.3);
- `"insufficient"` — a number below `MIN_REAL_OBS`;
- `"measured"` — `>= MIN_REAL_OBS`.

This is what keeps §1.4 distinguishable in the output.

**(d) `_split_by_support(rows, min_real_obs)`** — *new helper.*
Returns `(supported, unsupported)`. Supported requires
`_support_state(rec) == "measured"`. Unknown and insufficient both go to
`unsupported` **[D]**: assuming adequate support is the exact mistake this
change exists to prevent.

**(e) `_bucket(rows, min_real_obs=MIN_REAL_OBS)`** — *changed.*

- Model/interval metrics (`mae`, `coverage`, `mean_width`, `winkler_score`,
  `hit_rate`, `coverage_width_criterion`) computed over **`supported` only**;
- `n_scored` stays the true total, so accounting is total and never lossy;
- **new** `n_measured`, `n_insufficient_support`, `n_unknown_support`,
  `min_real_obs`.

**(f) `summarise(...)`** — *changed.*
Gains `min_real_obs: int = MIN_REAL_OBS`; passes it to every `_bucket`; uses it
in the bucket labels (replacing the hardcoded `20`); records it plus a
top-level `support` block:

```python
"support": {"min_real_obs": n, "n_scored": …,
            "n_measured": …, "n_insufficient": …, "n_unknown": …}
```

**(g) `render_report_markdown(report)`** — *changed.*
Adds one sentence when anything was refused, naming both counts, and adds
`measured` / `insufficient` columns to `_table` so every stratum shows them.

Exact wording chosen so it cannot be mistaken for a failure:

> *"**N** record(s) were scored but are not measured: their series carry fewer
> than `MIN_REAL_OBS` real observations, or the record predates support capture
> and the data needed to measure it no longer exists. They are counted here, not
> silently dropped."*

### 2.2 `operator1/monitoring/score_runs.py` — pass the threshold

`write_report` (`:385-395`) calls `pl.summarise(scored)`; it gains an optional
`min_real_obs` forwarded to the ledger, defaulting to `MIN_REAL_OBS`. No
behaviour change otherwise. **[V]** this is the only production caller.

**No support refresh is added here** — see §1.3: `score_due` has no company
cache (it downloads OHLCV for outcomes only), and `write_report` reads the
ledger alone. Adding a refresh would require inventing data.

### 2.3 `dashboard.py` — show the refusal instead of a blank

The Accuracy page (`:1941-1957`) renders `n_scored`, `mae`, `coverage`,
`mean_width`, `hit_rate`. Changes:

- add a `measured` card;
- when `overall.n_measured == 0`, render the metric cards as
  **"n/a"** plus a one-line reason: *"scored but not measurable — see support
  counts"*.

Rationale **[D]**: today `n/a` means "no data yet"; after this change it can
also mean "data exists but cannot support the claim". A reader must be able to
tell those apart, which is the entire point of the change.

### 2.4 Files that do **not** change (checked, not assumed) **[V]**

| File | Why unaffected |
|---|---|
| `monitoring/evaluation_charts.py` | reads `by_horizon`, `size_stratified_coverage`, `cross_sectional` — all keep their shape |
| `steps/cache_handler.py:3768` | that `summarise` is the merge summariser, a different function |
| `models/conformal.py` | `_bucket_key`/`_scores` are unrelated concepts |
| `models/*`, `analysis/*`, `report/*` | zero `n_real_obs` references today; none added |
| `monitoring/model_run_log.py` | separate JSONL and separate summariser |

---

## PART 3 — Ripple analysis, and what it changes

### R1. Existing test fixtures omit `n_real_obs`, so they would all go `nan` **[V]**

`tests/test_prediction_ledger.py::_record` builds records with
`schema_version, record_id, run_id, variable, horizon, point, lower, upper` —
no support field. Under the gate every one of them is `"unknown"`.

Measured impact **[V]**:

| Test | Line | Asserts | Outcome |
|---|---|---|---|
| `test_summarise_counts` | 253 | `n_scored == 2` | passes (`n_scored` is the true total) |
| `..._empty_ledger` | 269 | `isnan(overall.mae)` | passes |
| `test_summarise_reports_interval_metrics` | 478 | keys present | passes (keys exist, values `nan`) |
| `test_score_due_then_report` | 564 | `overall.coverage ≈ 1.0` | **breaks** — no support on the fixture |

**Decision [D]:** fix the fixture, not the gate. `_record` gains
`n_real_obs=100, n_real_obs_method="ohlcv"` as a default, because a fixture
claiming a real series is what these tests model. Tests specifically about
insufficiency pass `n_real_obs=5` explicitly.

This is not weakening a test: before this change the fixtures implicitly
asserted that a record with **no** support yields metrics — which *is* the
defect.

### R2. The `0-19` bucket becomes self-consistent

Today it prints MAE for the members its own label calls too small. After the
gate, `n_measured == 0` there and its metrics are `nan`, so the bucket becomes a
demonstration of the gate instead of a contradiction.

### R3. Three metrics are deliberately **not** gated **[D]**

- `size_stratified_coverage` buckets by interval **width**, a property of the
  prediction, not of sample support; gating it would make it undefined for the
  narrow-band case it exists to detect.
- `prediction_autocorrelation` is a property of the forecast sequence.
- `cross_sectional_ic` is a property of the panel, and already guards on
  `min_instruments`.
- `prediction_turnover` (added later, `plans/o4-prediction-turnover-plan.md`) is a
  property of the forecast *sequence* like autocorrelation: it asks how much the
  forecast churned, which is measurable from two observations regardless of how many
  real filings back the series.

Recorded here so none of them is "fixed" later by accident.

### R4. `coverage_n` / `hit_rate_n` / `winkler_n` need no change

They are computed from the filtered rows, so they report the measured count
naturally. The added `n_measured` makes the distinction explicit for readers.

### R5. What published numbers move **[D]**

Metrics on thin or unmeasurable series move from a number to `nan`. That is the
intended correction and matches the module's own convention ("small samples
report nan, never 0"). **No forecast, interval, profile or report value
changes** — the gate sits only in the accuracy summary.

### R6. Could the gate hide a regression? **[D]**

A future bug setting `n_real_obs = 0` everywhere would blank every metric.
Mitigation: `n_scored` stays truthful, and `n_insufficient_support` /
`n_unknown_support` are reported at every level, so "0 measured of 114" is
visible rather than empty. A test pins the mixed case.

### R7. Ordering **[V]**

`score_due` writes outcomes, then `write_report` summarises. Nothing is inserted
between them, because there is nothing to recompute from (R/§1.3).

---

## PART 4 — Execution order, each step gated

| # | Step | Gate |
|---|---|---|
| 1 | `MIN_REAL_OBS`, `_real_n`, `_support_state`, `_split_by_support` | module imports; no behaviour change yet |
| 2 | Gate `_bucket`; add the four new keys | mixed-support fixture reports both counts |
| 3 | Thread `min_real_obs` through `summarise` + `score_runs.write_report` | ledger tests pass after the R1 fixture fix |
| 4 | Label change in `by_n_real_obs` (reads the constant) | the `0-19` bucket shows `n_measured == 0` |
| 5 | Markdown + dashboard surfacing | report and page distinguish measured from unsupported |
| 6 | Negative control: `min_real_obs=0` restores today's numbers | byte-identical metrics |

Steps 1-2 are additive and change no published number until step 3 lands.

---

## PART 5 — Verification

```bash
# 0. module integrity first -- the failure mode of a half-applied edit
.venv/bin/python -c "import operator1.monitoring.prediction_ledger"

# 1. the gate
.venv/bin/python -m pytest tests/test_prediction_ledger.py -q
.venv/bin/python -m pytest tests/test_ledger_ic_stability.py \
    tests/test_prediction_autocorrelation.py tests/test_metrics_json_validity.py \
    tests/test_evaluation_charts.py -q

# 2. ruff, both commands, as the repo requires
ruff check . && ruff format --check .

# 3. whole suite
.venv/bin/python -m pytest tests/ -q
```

Acceptance criteria:

1. A record with `n_real_obs >= 20` yields the same numbers as today.
2. A record below the threshold, absent, or legacy-`empty` yields `nan` for every
   model and interval metric, is counted in the appropriate support counter, and
   is **never** dropped from `n_scored`.
3. `min_real_obs=0` reproduces today's numbers exactly — proving nothing else
   changed.
4. The committed 114-record ledger reports `n_measured = 0` and
   `n_unknown_support = 11` (or 114 pre-filter), with no exception raised.

---

## PART 6 — What this plan does NOT do

- It does not change any forecast, interval, profile or report value.
- It does not backfill support for the legacy records — the data is gone (§1.3).
- It does not gate `size_stratified_coverage`, `prediction_autocorrelation` or
  `cross_sectional_ic` (R3).
- It does not implement any other item from
  `qlib-patterns-adoption-round-2.md`.