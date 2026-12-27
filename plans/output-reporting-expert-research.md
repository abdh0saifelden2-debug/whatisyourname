# Output & reporting + computation models: what the experts actually do

*2026-12-13. Research-first, per the user's instruction: "find and research projects
that implement them correctly first since what we have here is an AI slop of
implementation … try seeking Microsoft's Qlib or Google's Quant lib structures first
… then list all the structure that we need to fulfill the task."*

Every claim below is `[V]` = verified by reading the actual source or executing our
code, with the file/line or command shown. `[D]` = a decision with its reason. This
document is *research*; the implementation plan is PART 5 and `plans/` siblings.

Sources read at origin (downloaded to `$ALPHACODE_SCRATCH_DIR/expertise/qlib/`):

| File | Lines | What it is |
|---|---|---|
| `qlib/workflow/record_temp.py` | 700 | `RecordTemp` → `SignalRecord` → `SigAnaRecord` → `PortAnaRecord` lifecycle |
| `qlib/workflow/recorder.py` | 538 | artifact storage, metrics logging |
| `qlib/model/riskmodel/base.py` | 147 | `RiskModel` template-method covariance estimator |
| `qlib/model/riskmodel/{structured,shrink}.py` | 94 / 259 | `StructuredCovEstimator`, `ShrinkCovEstimator` |
| `qlib/contrib/evaluate.py` | — | `risk_analysis` — the canonical metric registry |
| `qlib/contrib/report/graph.py` | 384 | `BaseGraph` → `SubplotsGraph` template |
| `qlib/contrib/report/analysis_position/{risk_analysis,report,cumulative_return,score_ic}.py` | 297/248/273/71 | position analysis |
| `qlib/contrib/report/analysis_model/analysis_model_performance.py` | 357 | model performance analysis |
| `qlib/contrib/eva/alpha.py` | 215 | alpha evaluation |

---

## PART 1 — Google's answer, stated honestly

`[V]` `google/tf-quant-finance` has **no reporting or evaluation layer**. Its top
level is `black_scholes, datetime, math, models, rates, types, utils,
experimental`; a recursive grep for `report|analytic|metric|evaluat|performance|tear`
returns only `api_docs/.../rates/analytics/*` — i.e. *present-value analytics of
cashflows*, not performance reporting.

**[D] Conclusion, and it is a real answer not a dodge: Google's library is a
*pricing and simulation* library.** It cannot be a donor for output/reporting, and
demanding one from it would be the "take from the experts" instruction misfiring
into taking from the wrong expert. Where we already borrowed from it (Monte Carlo
draws, prefix-sum identity, sampling/valuation separation — `plans/
monte-carlo-adoption-review.md`) was the correct domain. `[V]` the only Google
project in this space is `tf-quant-finance` (5.6k★); there is no second one.

For reporting the donors are **Qlib** (position/signal/model analysis), and where
Qlib is silent, the established Python quant-reporting projects are `quantstats`,
`pyfolio` (archived), `empyrical` (the metric library pyfolio used), and `bt`. This
document marks which of those are needed per gap in PART 3.

---

## PART 2 — What Qlib's structure actually is, and what it buys

### 2.1 The record lifecycle is the single most transferable idea `[V]`

`RecordTemp` (`record_temp.py:29`) is a template with five methods and, crucially,
**two class attributes that declare the contract**:

```python
artifact_path = None  # where this record's outputs live
depend_cls = None  # which record must exist before this one runs
```

and five verbs: `generate(**kwargs)` (abstract), `load(name, parents=True)`
(walks up `depend_cls` to find an artifact produced by an earlier record),
`list()` (declares the artifacts it produces), `check(include_self, parents)`
(raises `FileNotFoundError` if the declared artifacts are not actually present),
`save(**kwargs)` (delegates to `recorder.save_objects(get_path())`).

Two properties of that design are worth stealing *precisely*, and one is worth
rejecting:

- **`list()` is a declaration that `check()` enforces.** This is the
  declare-then-verify pattern, and it is the structural cure for the defect class
  this repo keeps finding (F09, F11, F24, `n_real_obs`, `SegmentPlan`: something
  built, wired far enough to look used, consumed by nothing). A record that
  declares `["ic.pkl", "ric.pkl"]` and does not produce them **fails loudly**.
- **`depend_cls` makes ordering a declared fact, not an accident.** `SigAnaRecord`
  depends on `SignalRecord`; `PortAnaRecord` depends on `SignalRecord`. There is no
  way to run analysis before signals and get a silently-wrong number.
- **Rejected:** `load(parents=True)` walking the class hierarchy with
  `class_casting` — that is Qlib's experiment-tracking convenience, and adopting it
  would drag an artifact store into a repo that has `cache/` and JSONL ledgers
  already. We take the *contract*, not the storage.

`SigAnaRecord._generate` (`:317`) then computes, in 20 lines, the metric set:
```python
ic, ric = calc_ic(pred, label)
{"IC": ic.mean(), "ICIR": ic.mean()/ic.std(),
 "Rank IC": ric.mean(), "Rank ICIR": ric.mean()/ric.std(),
 + optional long-short ann return / ann sharpe}
```
and `ann_scaler=252` is a **constructor parameter**, defaulted, overridable — not a
literal buried in a formula. That is the difference from our code (PART 3.2).

### 2.2 `risk_analysis` is one function, and the docstring is the lesson `[V]`

`qlib/contrib/evaluate.py:risk_analysis(r, N=None, freq="day", mode="sum"|"product")`
returns exactly five metrics:

```
mean, std, annualized_return, information_ratio, max_drawdown
```

Two things in it matter more than the formulas:

1. **`mode` is explicit and documented.** `"sum"` = arithmetic accumulation
   (linear returns); `"product"` = geometric/compounded. The docstring says, in
   Qlib's words: *"Qlib tries to cumulate returns by summation instead of
   production to avoid the cumulated curve being skewed exponentially."* A reader
   cannot be confused about which convention produced a number, and
   `max_drawdown` is computed **differently** in the two branches — arithmetic in
   `sum` mode, percentage-from-peak in `product` mode.
2. **`N` (the annualization scaler) is a parameter** with `freq` → scaler
   (`day:238, week:50, month:12`) as the alternative. Note 238, not 252 — Qlib
   deliberately uses 238 business days and *says so in a table*.

### 2.3 `analysis_model_performance` — four analyses, one of which we lack entirely `[V]`

| Qlib function | Produces | Do we have it? |
|---|---|---|
| `_group_return(N=5)` | quantile groups 1..N, `long-short`, `long-average`, cumulative by group | **partly** — `evaluation_charts.quantile_spread` |
| `_pred_ic()` | IC (pearson) and Rank IC (spearman) series, monthly IC, IC histogram, IC QQ | **yes** — `_ic_block`, `rank_ic_series` |
| `_pred_autocorr(lag=1)` | rank-based autocorrelation of the *prediction series* | **yes** — `prediction_ledger.prediction_autocorrelation` (retracted below) |
| `_pred_turnover(N, lag)` | fraction of top-N predictions that changed between periods | **NO** — and our grep hits were accounting `asset_turnover`, a different concept |

`_pred_turnover` is the one genuine hole. Its formula is stated completely in the
source: `1 - |top_N(t) ∩ top_N(t-lag)| / N`. It answers "how much does the model's
recommendation churn", which in a cost-aware backtest directly drives transaction
costs. `[D]` This is the highest-value single addition on the model-analysis side.

### 2.4 `RiskModel` — the shape a computation model should have `[V]`

`riskmodel/base.py:40` is a textbook template method: `predict()` handles nan
policy, centering, price→return conversion, `scale_return`, correlation
conversion, and decomposed components; `_predict()` is the only overridable part;
`_preprocess()` centralises nan handling with a **declared three-way policy**
(`MASK_NAN | FILL_NAN | IGNORE_NAN`).

`[D]` The transferable idea for **any** computation model we clean up: *the model
owns one `_predict`; the base class owns input hygiene and output conventions.* Our
models currently each re-implement nan handling, scaling and metric computation,
which is why the same defect (unmeasurable error, wrong units, silent nan) recurs
in M2/GARCH/HAR.

### 2.5 `contrib/report/graph.py` — graph construction separated from analysis `[V]`

`BaseGraph` holds data + layout and subclasses only override `_get_data()`
(`ScatterGraph`, `BarGraph`, `DistplotGraph`, `HeatmapGraph`, `HistogramGraph`,
`SubplotsGraph`). Analysis functions return *figures*, never metrics; metrics are
computed in `evaluate.py`/analysis functions and logged separately.

`[D]` This separation is why Qlib can log metrics to an experiment tracker
(`recorder.log_metrics(**{f"{freq}.{k}": v})`) **and** render figures from the same
run without either knowing about the other. Our `evaluation_charts.py` computes
plot data inline in each chart function, so the same quantity is derived once for a
chart and again for the report.

---

## PART 3 — Measured state of *our* output layer (this is the "AI slop" audit)

### 3.1 Return metrics: product-mode accumulation, with inconsistent annualization `[V]`

`report/profile_builder.py:740-770`:

```python
total_return = (last - first) / first  # simple price return
years = trading_days / 252.0
annualised_return = (1 + total_return) ** (1 / years) - 1  # geometric
annualised_vol = daily_returns.std() * 252**0.5  # arithmetic
sharpe = annualised_return / annualised_vol  # mixed conventions
max_dd = ((close - close.cummax()) / close.cummax()).min()  # percentage
```

Three separate problems, each measurable:

1. **The Sharpe is a ratio of a geometric numerator to an arithmetic-scaled
   denominator.** Qlib avoids exactly this by parameterising `mode`; the mixing is
   not a rounding difference, it is a different quantity from any standard Sharpe.
2. **`252` is hardcoded twice, and the repo already has a frequency registry.**
   `[V]` `operator1/freq_constants.py` provides `get_periods_per_year()` and
   `get_vol_annualization()` keyed on `D/W/M/Q/S/A`. This file does not import it.
3. **`max_dd` here is percentage-from-peak on *price*** — which for a
   non-negative price series is equivalent to Qlib's `product` branch, so that one
   is right. `[V]` Measured: `sum`-mode and `product`-mode give identical
   drawdowns for a price series, different ones for a signed return series.

**[D]** The fix is not "pick product and be done": it is to adopt Qlib's `mode`
parameter and route every annualization through `freq_constants`, so the convention
is stated at the call site and the frequency is honoured. This is a **published
number** change, so it needs its own before/after gate.

### 3.2 `sqrt(252)` bypasses the registry in five files `[V]`

Measured, `operator1/` excluding `freq_constants.py`:

```
BYPASS  operator1/features/private_company_proxies.py      (3 sites)
BYPASS  operator1/features/six_derived_proxies.py          (1)
BYPASS  operator1/models/dtw_analogs.py                     (1)
BYPASS  operator1/models/financial_health.py                (1)
BYPASS  operator1/report/profile_builder.py                 (2)
```

`[V]` None of these five imports `freq_constants`. Consequence: under the
multi-frequency pipeline (`frequency_pipeline.mode`), a weekly run annualizes a
weekly σ by √252 — a factor of `sqrt(252/52) ≈ 2.2×` too large. The registry that
solves this already exists and is used elsewhere (`freq_constants.py:128`), so
this is a **plumbing-dedup** defect of exactly the class `plumbing-dedup-tier1-plan.md`
covers, not a modelling question.

### 3.3 `volatility_har` is a pseudo-key that shares a namespace with real variables `[V]`

`forecasting.py:3463-3477` writes `result.forecasts["volatility_har"]` and a
`ModelMetrics(variable="volatility_har")`. Measured consequence: `[V]`

```
run_forecasting(cache, variables=["close", "volatility_har"])
 -> model_used["volatility_har"] == "har_rv"
 -> records for volatility_har: [('har_rv', True)]
 -> forecast published: {'1d': 0.018399, '5d': 0.018407}
```

So if `volatility_har` is ever a *real* variable, the HAR block **overwrites its
forecast and its only metrics record**. Today it is not a tier variable, so nothing
breaks — but the name is in the same namespace as variables with no reservation.
`[V]` It does reach `multi_frequency_runner.py:315`'s generic
`forecasts.items()` loop (so my first conclusion, "no consumer, delete it", was
**wrong** and is retracted).

**[D]** Fix: carry it as a **separate field**, not a dict key that looks like a
variable. Qlib's own precedent is `Return`-typed analysis artifacts rather than
smuggling a different unit into the prediction table.

### 3.4 HAR-RV's error is unmeasurable *and* its forecast is the wrong quantity `[V]`

The code comment claims: *"rmse stays NaN … arch fits variance in arch's internal
units and returns no comparable error, so inventing one would corrupt the weights."*
That claim is **false**, and I measured it three ways:

```
forecast(horizon=1) attributes:
  mean               = [1.33583769]     <- conditional mean of realized VARIANCE
  variance           = [4.37719849]     <- equals sigma2, the model's RESIDUAL variance
  residual_variance  = [4.37719849]
sigma2 = 4.3772     y.mean() = 1.3924     const/(1-sum φ) = 1.4070
```

- `forecast().mean` is the conditional variance forecast. `sqrt()` of it is
  directly comparable to realized vol, so **a comparable error absolutely
  exists** — a rolling-origin holdout is straightforward.
- The value our code publishes comes from `forecast().variance`, which is
  **`sigma2`, the residual variance** — *not* the conditional variance. Measured
  rolling 1-step holdout (60 origins, GARCH-like series):
  ```
  our published series: mean 0.021102, sd 0.000129   <- a CONSTANT
  actual realized vol : mean 0.010136, sd 0.007059
  rmse 0.013042 (skill vs predicting-the-mean: 1.848)
  naive(prev RV) rmse 0.010807   <- the naive forecast BEATS us
  ```
  A constant output that is 2.1× too high with no AR structure is the signature of
  reading a parameter instead of a forecast, not of a hard modelling problem.

**[D]** So M3 is two defects, not one: (a) the wrong `forecast` attribute, and (b)
the missing `rmse` that let (a) go unnoticed. This is M2's exact lesson —
*unmeasurable error hides a real bug* — repeating in a second model, which is
evidence that the pattern is systemic rather than a one-off.

### 3.5 Naming drift between the accuracy layer and the report layer `[V]`

- `prediction_ledger` uses `ic_mean`, `ic_std`, `icir`; Qlib uses `IC`, `ICIR`.
- `evaluation_charts` uses `rank_ic_series`; Qlib `Rank IC`.
- `profile_builder` emits `sharpe`, `max_drawdown`; Qlib emits
  `information_ratio`, `max_drawdown`.

`[D]` Not proposing a rename of published report keys (that breaks consumers for
cosmetics). Proposing **one internal metric vocabulary** with Qlib's names, mapped
at the render boundary.

### 3.6 What we have that Qlib does not `[D]`

Stated so the port is not mistaken for a replacement: interval metrics
(`winkler_score`, `coverage`, `coverage_width_criterion`, `mean_width`) and a
**sample-support gate** (`n_real_obs`, `plans/n-real-obs-gating-plan.md`). Qlib has
no probabilistic-interval evaluation at all — it is a point-forecast library. These
stay ours; Qlib's `DropnaLabel.is_for_infer()` type-level "this statistic is not
valid here" is the *idea* we already adopted for support gating.

---

## PART 4 — Ripple analysis (iterated until it stopped producing new findings)

Each pass below named files; the next pass checked those files. I stopped when a
pass produced no new file.

**Pass 1 — direct consumers of the things I want to change.**
`profile_builder.return_statistics` → read by `report_generator` (§19.x), by the
dashboard, and by `report_generator`'s summary card. `volatility_har` →
`multi_frequency_runner:315`. HAR metrics → `compute_ensemble_weights`,
`compute_bma_between_model_std` (both filter on finite rmse and on
`m.variable == variable`).

**Pass 2 — those consumers' consumers.** `[V]`
`compute_bma_between_model_std` (`prediction_aggregator.py:513-535`) requires
`m.variable == variable` **and** finite rmse. Therefore giving HAR a real rmse with
`variable="volatility_har"` does **not** pollute a `close` BMA — a variable-scoped
record cannot cross into another variable's weighted mean. `compute_ensemble_weights`
(`:415-446`) keys by `model_name` only and takes the *min* rmse per name, so a
weekly-σ rmse could not only beat a daily-σ rmse, it would become `har_rv`'s weight
everywhere. **New finding, and it changes the design:** HAR's records must be
scoped and its weights must not be pooled across units.

**Pass 3 — chasing that finding.** `compute_ensemble_weights` is called by
`_compare_*` in `model_diagnostics`, by the profile's ensemble section, and
(F03) by `aggregate_forecasts`. So a unit-mixing rmse would move the profile's
ensemble block too. `[V]` confirmed by reading the F03 call site.

**Pass 4 — the numbers that move.** With `mode`-parameterised return metrics:
`sharpe`, `annualised_return`, `annualised_vol`, `max_drawdown` in
`profile["return_statistics"]`, hence the report table and the dashboard card. With
`freq_constants` routing: whatever is computed in a non-daily run — `[V]` today
that is `dtw_analogs.outcome_volatility`, `financial_volatility`,
`six_derived_proxies eq_vol`, and `profile_builder.annualised_vol`. Enabling the HAR
fix: `forecasts["volatility_har"]` becomes a real forecast, and a new
`volatility_har` rmse appears. **No** change to close/revenue/fcf_yield BMA
(Pass 2).

**Pass 5 — tests that pin current behaviour.** `[V]`
`tests/test_model_forecast_values.py:128` asserts `np.isnan(rec.rmse), "rmse must
stay NaN"` — this test **encodes the defect** and must be inverted deliberately,
with the reason recorded. `tests/test_frozen_enforcement.py` is unaffected.
`test_global_lightgbm_scale.py` unaffected.

**Pass 6 — did anything new appear?** Only one: `n_real_obs` support gating
(`n-real-obs-gating-plan.md`, PART 3) must be applied *before* any new metric is
published, or the new metrics inherit the same unsupported-sample problem. No new
files beyond Pass 5's.

---

## PART 5 — The structure we need (the deliverable), ranked by evidence

Ranked by *measured evidence of being wrong*, which is this repo's stated rule,
not by tidiness.

| # | Gap | Measured evidence | Donor structure to adopt | What changes |
|---|---|---|---|---|
| **O1** | Return metrics mix geometric numerator with arithmetic denominator; `252` hardcoded | `profile_builder.py:747-770`; formula reads as above | Qlib `risk_analysis(r, freq, mode)` — **5 metrics, explicit `mode`** | new `operator1/report/return_metrics.py`; `profile_builder` delegates |
| **O2** | `sqrt(252)` bypasses the existing frequency registry | 5 files, 8 sites, 0 imports `freq_constants` | our own `freq_constants.get_vol_annualization()` | 5 files route through the registry |
| **O3** | HAR publishes residual variance as the forecast; no comparable error | measured: constant 2.1× high, loses to naive; `forecast().mean` exists | — (correct attribute) + rolling-origin holdout, as in M2's fix | `forecasting.py` HAR block; invert one test |
| **O4** | No prediction turnover analysis | grep: our "turnover" hits are accounting `asset_turnover` | Qlib `_pred_turnover(N, lag)` = `1 - |top_N∩top_N(-lag)|/N` | new analysis in `monitoring/`, one chart |
| **O5** | `volatility_har` shares the variable namespace | measured: clobbers a real `volatility_har` variable | Qlib's typed analysis artifacts | separate field on `ForecastResult` |
| **O6** | Model analysis metrics computed ad-hoc per chart; no shared vocabulary | `evaluation_charts` derives plot data inline; names drift from the ledger | Qlib `SigAnaRecord` metric block + `RecordTemp.list()`/`check()` declare-then-verify | `monitoring/metrics_registry.py`; adopt `list()`/`check()` for analysis artifacts |
| **O7** | No `RecordTemp`-style contract for analysis artifacts | F09/F11/F24 pattern: built, unconsumed | Qlib `RecordTemp` (`artifact_path`, `depend_cls`, `list`, `check`) | `monitoring/analysis_record.py` |
| **O8** | No model-performance group-return convention | `quantile_spread` exists but differs from Qlib's N-group + long-short + long-average | Qlib `_group_return(N)` | extend `evaluation_charts` |

### Status of this ranking (updated after implementation)

| # | Status | Evidence |
|---|---|---|
| **O1** | **DONE** (`79d5fb1`) | Qlib's `mode=sum|product` adopted; default `product` measured numerically inert (deltas 0.0e+00); drawdown now differs by mode by design |
| **O2** | **DONE** (`79d5fb1`) | 8 sites / 5 files routed through `freq_constants`; repo-wide guard test; weekly error was 2.20x |
| **O3** | **DONE** (`43dad24`) | read `forecast().mean` not `.variance` (which is `sigma2`); real holdout RMSE 0.007659 beating every causal baseline |
| **O5** | **DONE** (`43dad24`) | `har_vol_forecast`/`har_vol_metrics` fields; reserved `_HAR_SYNTHETIC_VAR`; collision reproduced then eliminated |
| **O6** | **DONE** (`0dbb66e`) | `monitoring/metrics_registry.py`; vocabulary derived from a live `_bucket` call, verified in both directions |
| **O7** | **DONE** (`0dbb66e`) | `monitoring/analysis_record.py`; `RecordTemp` contract, first adopter `write_report` |
| **O4** | **DONE** (`93d142e`) | `prediction_turnover`; donor formula kept as `set_turnover`, honest single-series `relative_change` |
| **O8** | **OPEN** | Qlib `_group_return(N)` — group returns + long-short + long-average |
| — | **M4 refuted** (`6e2c66f`) | the distributional model was correct; the recorded claim was inverted. Donor `ngboost` `predict`/`pred_dist` confirms the split |

**Ordering: O2 → O1 → O3 → O5 → O6/O7 → O4/O8.** O2 first because it is mechanical
and provable (byte-identical at D frequency). O1 second because it is the
published-number change and needs the gate O2 gives it. O3/O5 are local. O6/O7 are
structural and should come after the metric set has stopped moving. O4/O8 are
additive.

## PART 6 — What this document does NOT claim
- It does not claim Qlib is better than us everywhere: we have interval metrics and
  support gating it lacks (§3.6).
- It does not claim `quantstats`/`pyfolio` were read: they are named as donors for
  D-1..D-3 **only if** Qlib's structure proves insufficient. Qlib's five-metric
  `risk_analysis` already covers O1, so `[D]` no third-party dependency is added.
- It does not propose deleting `volatility_har`'s output: my first read said "no
  consumer", a generic loop disproved it, and that retraction is in §3.3.