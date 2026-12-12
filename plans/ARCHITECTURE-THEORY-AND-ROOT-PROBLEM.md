# Operator 1: How the App Actually Works — and the Real Problem

*Written from measured code behaviour, not from the plans folder. Every number
below was produced by running the code.*

---

# PART 1 — THE THEORY: what this machine is and how data moves through it

## 1.1 The one-sentence model

Operator 1 is a **hypothesis generator**: it takes one company, reconstructs its
financial state from filings, generates ~120 derived quantities, runs ~30
forecasting models and ~20 scoring models over them, and emits a **narrative
claim** about what happens next.

It is *excellent* at the "reconstruct and describe" half. It has **no mechanism
to determine whether its forward-looking claims are true.** That is the whole
problem, and Part 2 builds the case.

## 1.2 The pipeline as a data-transformation chain

Measured from `main.py` (3,679 lines, 9 numbered steps) and verified by running
each stage:

```
[25 wrappers]  raw regional filings (XBRL / PDF / ZIP / HTML / scraping)
     |          ~25 markets, 10 Tier1 + 15 Tier2
     v
[canonical_translator]  region-specific concepts -> ONE canonical schema
     |                  8 accounting standards (US-GAAP, IFRS, UK-GAAP, CAS, JGAAP...)
     |                  32-48 field maps per standard
     |                  OUT: long DF  (canonical_name, value, report_date, filing_date)
     v
[data_reconciliation]   alias merge, filing_date >= report_date validation,
     |                  dedup (keep latest amendment), 180d staleness flag
     v
[frequency_separator]   detect A/Q/S per column (Bayesian gap classification)
     |                  Chow-Lin / Denton disaggregation for flows
     v
[frequency_interpolator] periodic -> daily.  STOCK (balance) = linear interp.
     |                  FLOW (income/cashflow) = distribute the period total.
     |                  Emits {col}_confidence and interp_confidence_{col}
     v
[Step 4 cache builder]  OHLCV = the DAILY SPINE.  all statements as-of merged
     |                  on report_date (or filing_date with --pit-mode).
     |                  IN:  ~20 columns
     |                  OUT: ~20 columns, DatetimeIndex, daily
     v
[Step 4b estimator]     3 phases.  P1 identity fill (revenue-costs=profit etc).
     |                  P2 classify missingness MAR/MCAR/MNAR.
     |                  P3 impute: MICE / GP / matrix completion / Heckman / GAIN.
     |                  OUT: {var}_final, {var}_source, {var}_confidence
     v
[Step 5 derived]        ONE module -> +200 columns  (measured: 20 -> 220)
     |                  22 sequential computation stages
     |                  emits is_missing_{var} and invalid_math_{var} per ratio
     v
[Step 5 analysis]       survival mode, hierarchy weights, financial health,
     |                  fuzzy protection, USS controller, economic planes
     v
[Step 5e-f linked]      1 LLM call -> peer/supplier/customer names + market_id
     |                  then per-entity PIT fetch -> linked_caches
     v
[Step 6 temporal]       staged runner, 46 sub-stages.
     |                  regime (HMM/GMM/PELT), Granger, transfer entropy,
     |                  cycle decomp, Boruta/PIMP/mRMR feature selection,
     |                  forecasting cascade, MC, copula, transformer, PF,
     |                  conformal, DTW, SHAP, Sobol
     v
[Step 7 profile]        ~20 sections, ~516 cache columns + ~346 result fields
     |                  OUT: cache/company_profile.json
     v
[Step 8 report]         markdown (3 tiers) + PDF + HTML + tearsheet
```

## 1.3 The cache: the real interface between every module

The single most important object is **`cache`** — a daily DataFrame. Every module
reads it and most mutate it. Measured column growth:

| Stage | Columns | Note |
|---|---|---|
| Step 4 (OHLCV + financials) | **20** | the honest core |
| Step 5 `derived_variables` only | **220** | **+200 from ONE module, 1.85 s** |
| — of which metadata | **106 (48%)** | 83 `is_missing_*` + 23 `invalid_math_*` |
| Full pipeline (per plans) | ~516 | + linked, macro, HF, multi-freq |

Two consequences that matter more than they look:

1. **48% of the frame is bookkeeping, not signal.** `is_missing_*` and
   `invalid_math_*` are diagnostics. They inflate every downstream loop, every
   pickle, every snapshot — and they are the reason `_init_extra_vars` needs a
   40-line prefix blocklist to stop diagnostics being *forecast*.
2. **Every module writes into the same object.** There is no typed contract
   between them, only column-name convention. That is why the entity-discovery
   `market_id` bug existed, why `return_5d` can be silently unforecast (§1.5),
   and why the plans folder contains 31 `fix-*` documents. The architecture has
   **convention-based coupling at global scale**.

## 1.4 What each functional family actually does to the data

| Family | Representative fn | Input | Transformation | Output |
|---|---|---|---|---|
| **Wrappers** | `get_income_statement(id)` | ticker/market | HTTP + parse + concept map | long DF with `report_date`, `filing_date` |
| **Translator** | `pivot_to_canonical_wide()` | long DF | pivot on `report_date`, map concepts | wide DF |
| **Interpolator** | `interpolate_statement_to_daily()` | 8 quarterly rows | stock=interp, flow=distribute | **504 daily rows** (see §2.2) |
| **Estimator** | `run_estimation()` | ragged cache | identity fill -> classify -> impute | `{var}_final/_source/_confidence` |
| **Features** | `compute_derived_variables()` | 20 cols | 22 stages of ratios | +200 cols, +106 diagnostics |
| **Analysis** | `compute_financial_health()`, `survival_mode()` | enriched cache | scoring + thresholds | scores, labels, regime |
| **Temporal** | `run_forecasting()` | 30 tier + 19 extra vars | model cascade per var | `forecasts[var][horizon]` + `metrics[].rmse` |
| **Aggregator** | `run_prediction_aggregation()` | forecasts + MC + conformal | RMSE-weight, band, clamp | `HorizonPrediction` per var/horizon |
| **HF** | `_compute_position_signal()` | scorecard + `return_5d` forecast | alpha x quality x survival x decay x conviction | signal in [-1, 1] |
| **Profile** | `build_company_profile()` | everything | serialise | `company_profile.json` |
| **Report** | `generate_all_reports()` | profile | render | md / pdf / html |

## 1.5 Where the data *actually* flows wrong (measured)

I traced the single most load-bearing number in the app: the **position signal**.
Its alpha comes from `forecast_result.forecasts["return_5d"]["5d"]`.

```
return_5d present in cache?          True   (220 cols)
return_5d in the 30 tier variables?  False  (survival_hierarchy.yml)
return_5d in extra_vars?             False  (measured: 19 vars, _init_extra_vars)
=> return_5d is NEVER forecast
```

So `forecasts.get("return_5d", {})` always returns `{}`, `val` is always `None`,
`alpha` is always `0.0`, and `_compute_position_signal` **always** falls through
to the hardcoded grade table:

```python
_grade_alpha = {
    "A+": 0.08,
    "A": 0.06,
    "B+": 0.03,
    "B": 0.01,
    "C+": -0.005,
    "C": -0.015,
    "D": -0.04,
    "F": -0.08,
}
```

The same dead read is in `fusion.py` path at `engine.py:1809`
(`_main_signal` always 0). **This is not a typo — it is the archetype of the
problem:** a number that looks like a prediction is, in production, a constant
table lookup. Nothing in the pipeline can notice, because nothing checks.

## 1.6 The evaluation surface: what the app can and cannot know

This is the crux, so it is stated precisely.

| Question | Can the app answer it? | Evidence |
|---|---|---|
| Does the pipeline crash? | **Yes** | try/except everywhere, `failed_modules` profile section |
| Are values present? | **Yes** | `is_missing_*`, `{var}_confidence`, coverage report |
| Is the cache internally consistent? | **Yes** | invariant guards, `data_quality_report.json` |
| Did the model fit its own test split? | **Yes** | `_compute_metrics(test, preds)` -> `metrics.rmse` |
| **Was the forecast right, 5 days later?** | **Written but ignored** | `validate_predictions()` computes `pct_error` and `actual_in_bounds`, writes `validation_results.json` — **read by nothing** (§2.1) |
| **Is the position signal profitable?** | **No** | no P&L, no hit-rate, no ledger |
| **Is the system better than last month?** | **No** | `predictions_summary.json` is **overwritten** per run; no append ledger |

The `--validate` flag exists and produces a comparison table. It is a
**dead-end report**, not a feedback loop: grep for `actual_in_bounds` /
`pct_error` outside `backtest_runner.py` returns nothing.

---

# PART 2 — THE ACTUAL PROBLEM (not code bugs)

## 2.1 Claim: the system is **open-loop**. It generates predictions and has no
mechanism that can tell it they were wrong.

Evidence, in order of strength:

1. `validate_predictions()` (`backtest_runner.py:2285-2445`) fetches actuals from
   yfinance, computes `error`, `pct_error`, `actual_in_bounds`, writes
   `validation_results.json`, and **returns**. No consumer. No gate. No
   threshold. A model that is 40% wrong and a model that is 2% right produce
   byte-identical downstream behaviour.
2. `predictions_summary.json` is **overwritten** every run
   (`backtest_runner.py:2167`). No append ledger exists. So even the raw
   material for "am I improving?" is destroyed.
3. No cross-run calibration exists anywhere: grep for
   `learn_from|calibrate_from_history|online_update|previous_run` across
   `operator1/` returns **nothing**.
4. `model_used[var]` records *which* model won RMSE on a train/test split — it is
   never joined to realised outcomes, so the model-selection policy is never
   graded.
5. `signal_ic` computes an information coefficient — the closest thing to a
   quality measure — but it is computed **within** the run from the cache, so it
   cannot detect a systematically bad forecast.

**Consequence.** Every improvement the plans folder pursues — ETS vs LSTM,
Beyond Bands, HF 30 methods, frequency-first, confidence bands — is an
*untested hypothesis about accuracy*, adopted because it is faster or more
sophisticated, never because it was measured to predict better. That is why
there are 31 `fix-*` documents: bugs are found by **reading**, not by a failing
metric.

## 2.2 Claim: much of the "signal" the models see is **manufactured**, and the
app cannot distinguish it from real data.

Measured on the real interpolator:

```
REAL quarterly filings in a 2y window : 8
Rows handed to the models             : 504
Distinct real values                  : 8
                                      -> 63 rows per real datapoint
```

`run_forecasting()` then trains Kalman/GARCH/VAR/ETS/LSTM/tree models on those
504 rows and reports `metrics.n_train` as if the sample were 500 observations.
It is **8 observations plus 496 arithmetic interpolations**. Any RMSE, any
confidence band, any IC computed on that series is measuring the smoothness of
the interpolation, not the predictability of the business.

This is not a bug in one module — the interpolator is doing exactly what it was
asked. The problem is **category**: the system has no representation of
"effective sample size" separate from "row count", so a 63x-inflated series is
indistinguishable from genuine high-frequency data. Note that the app *does*
compute an `interp_confidence_*` column — but it is used as a *feature*, never as
a **weight that reduces statistical claims**.

## 2.3 Claim: the architecture is **convention-coupled**, so correctness is
unmaintainable by inspection.

- One DataFrame, ~516 columns, mutated by ~78 modules, no typed contract.
- `_init_extra_vars` (`stage3_temporal.py:24-135`) is a **40-line hardcoded
  prefix allow/block list** deciding what gets forecast. This is the de-facto
  schema. `return_5d` fell through it (§1.5) and nothing noticed.
- `derived_variables` emits 106 diagnostic columns — 48% of the frame — which
  then must be excluded by name in multiple places.
- Two cache builders exist; one (`steps/cache_builder.py`, 28 KB, 12 functions)
  is imported **only by tests**.
- Four separate places compute a "position signal" / "main signal".

Every one of these is a place where a name change silently changes behaviour with
no error. That is why bug-finding is archaeology.

## 2.4 Claim: the model **cascade is a substitution tree, not an ensemble**, so
model diversity is illusory.

`run_forecasting` tries Kalman -> VAR -> LSTM -> tree -> ETS/baseline and keeps
the **first that succeeds** per variable (`model_used[var]` is one string). The
"ensemble" in the aggregator then RMSE-weights across *variables* and horizons,
not across competing models on the same variable. So:

- the plan's "40 min -> 2 min via ETS" is presented as neutral, but it changes
  *which model is used for 17 variables* — an untested accuracy change;
- `between_model_std` (BMA) is computed from `forecast_result.metrics`, i.e. from
  models that were fitted but **discarded** by the cascade;
- there is no mechanism to ask "would LSTM have been better here?" because the
  losers are not retained per-variable.

## 2.5 Claim: the confidence bands are **cosmetic**, not calibrated — and this is
a symptom, not the disease.

Already proven in the previous investigation: `abs_cap = |point| * 0.50` binds on
every ratio variable (`hw/|point| = 0.500000` exactly), and `survival_adjusted`
has zero effect on width. But notice *why* it went unnoticed for so long: because
**nothing ever measured empirical coverage.** With no coverage metric, a band
that is always 50% wide is indistinguishable from a calibrated one.

So the `abs_cap` bug is the *same disease* as §2.1: an output with no
verification. Fixing the cap without adding coverage tracking will simply move
the error somewhere else.

## 2.6 The synthesis

The real problem is not bugs. It is this:

> **Operator 1 is a very large open-loop signal generator.** It has world-class
> *input* engineering (25 markets, PIT correctness, 8 accounting standards,
> WAF bypass, LLM-free fallbacks) and world-class *throughput* (78 modules,
> 46 sub-stages) — bolted to **no outcome measurement, no error feedback, and no
> honest representation of how much real data it has.**

Everything downstream of "here is the cache" is unfalsifiable by construction.
That is why:

- **bugs are found by reading, not by tests** (31 fix docs);
- **"which model is better" cannot be answered**, so model choices are made on
  speed and fashion (ETS vs LSTM was decided by *wall-clock*, not accuracy);
- **performance work is the visible surface** (40 min -> 2 min) while correctness
  work is invisible and therefore never prioritised;
- **the plans folder grows** — each fix reveals another, because there is no
  metric to say "we are done".

## 2.7 A falsifiable framing of the goal

If the above is right, the highest-value work is **not** more models. It is
closing the loop. Concretely, in dependency order:

| Priority | What | Why it unblocks everything else |
|---|---|---|
| **1** | **Prediction ledger**: append `(run_id, date, var, horizon, point, lo, hi, model_used, n_real_obs)` to a durable store; never overwrite | Without history there is no evaluation. Currently `predictions_summary.json` is destroyed each run. |
| **2** | **Outcome joiner**: after N days, fetch actuals and append `(realised, error, in_bounds)` to the same ledger | Turns `validate_predictions` from a dead-end print into a dataset. |
| **3** | **Three metrics, reported per horizon and per model**: MAE, empirical coverage of the 90% band, and directional hit-rate | These three alone would have caught `abs_cap` (coverage ≠ 90%), caught §2.2 (compare per `n_real_obs` bucket), and made ETS-vs-LSTM an experiment instead of an opinion. |
| **4** | **Effective-sample-size discipline**: carry `n_real_obs` per column; refuse to report model metrics when it is < ~20; weight confidence by it | Kills the 63-rows-per-datapoint illusion. |
| **5** | **Retain cascade losers** per variable so model choice becomes a measured comparison | Makes "40 min -> 2 min" answerable as *accuracy cost*, not just speed. |
| **6** | **Typed contract for cache**: a declared schema (role: input / derived / diagnostic / prediction), so diagnostics stop being forecast and `return_5d`-class omissions become test failures | Removes the convention-coupling class of bug permanently. |

Only *after* 1–3 does the rest of the backlog become prioritiseable: you can then
ask "did Beyond Bands improve coverage?", "did frequency-first improve MAE at A
frequency?", "does the HF position signal beat buy-and-hold?" — and get numbers.

## 2.8 What I am *not* claiming

- Not that the app is worthless. The PIT data layer is genuinely strong, and
  several modules are mathematically sound.
- Not that all 31 fix-docs are noise — many are real defects (I verified 19 fixed
  and 5 open).
- Not that accuracy is bad. **I am claiming we cannot currently know**, which is
  a different and more actionable statement.
- Not that this needs a rewrite. Items 1–3 are additive: a ledger, a joiner, three
  formulas. They do not touch the model code.

---

# PART 3 — Where to head next (concrete)

**Stop** adding analytical modules until the loop is closed. Specifically:

1. **Build the ledger + joiner first** (priority 1–2). ~1 data file, ~2 functions,
   plus a scheduled `--score` invocation. No model changes.
2. **Then re-run the same backtest** and get: MAE per horizon, coverage per
   horizon, hit-rate. This is the first honest measurement the app will have had.
3. **Expect the numbers to be uncomfortable** — 48%-metadata cache, 63:1
   interpolated series, and a `0.50`-clamped band all predict wide, poorly
   calibrated intervals and weak directional skill. That is the useful result:
   it tells you which of the 78 modules actually contribute.
4. **Then** prioritise the module backlog by measured contribution, not by
   sophistication. Modules whose removal does not move MAE/coverage/hit-rate are
   candidates for deletion — and deleting is how the 516-column, 78-module surface
   becomes maintainable.
5. **Then** fix the specific bugs already proven (`abs_cap`, inverted intervals,
   `return_5d` not forecast) — each of which the metrics in step 2 would have
   caught automatically.

The single sentence version: **the app is currently optimised for producing
analysis; it needs to be optimised for being right — and it cannot report the
difference until it keeps score.**