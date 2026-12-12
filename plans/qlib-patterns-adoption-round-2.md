# Qlib patterns, round 2 — what remains worth taking, with evidence

*2026-12-12. Written after reading Qlib at source for this question:
`qlib/model/ens/ensemble.py`, `qlib/model/ens/group.py`,
`qlib/data/dataset/handler.py`, `qlib/data/dataset/processor.py`.

Round 1 (see `full-inventory-qlib-tfquant-structures.md`) closed all ten ADOPT
items: D1 covariance guard, D2/D2b array access + fragmentation, D3 ICIR in the
ledger, D6 prediction autocorrelation, D7 explicit extrapolation policy,
D8 `segment_cumsum`, D9 quasi-MC. D5 (TRA) and D10 (calendar) are recorded
closed. So this document only covers what round 1 did **not** reach.

Every claim below is marked **[V]** (verified in our tree this session, with the
location) or **[D]** (a design decision, with its reason).*

---

## PART 0 — A correction to the premise, before anything else

**`operator1/clients/supplement.py` is not scoring code.** **[V]**

- `grep -cE 'score|weight|confidence'` over the file returns **0**.
- Its public surface is enrichment only: `openfigi_enrich`, `openfigi_search`,
  `euronext_enrich`, `jpx_enrich`, `twse_enrich`, `b3_enrich`,
  `santiago_enrich`, `enrich_profile`.
- It has exactly one production caller: `operator1/clients/sg_sgx.py:877`
  (`from operator1.clients.supplement import enrich_profile`).

`scoring-models-review-and-research-inventory.md` already recorded this
("`supplement.py` has NO scoring"). It is an **ingestion-layer module**, so it
does not belong in any scoring consolidation. This is stated first because the
question that prompted this document grouped it with the scorers.---

## PART 1 — The issue list, each with its evidence

### I1. Corrections to this document, after reading the source **[V]**

An earlier draft of this section claimed "the losers are not retained per
variable". **That was wrong**, and reading
`_forecast_single_variable` (`forecasting.py:2710-2889`) disproves it:

| Claim in the earlier draft | What the code does |
|---|---|
| losers are discarded | **Every** attempt is appended to `metrics_list` (`:2802`, `:2817`, `:2837`, `:2855`) and merged into `ForecastResult.metrics` — each with `mae`, `rmse`, `n_train`, `n_test`, `fitted`, `error` |
| only the winner is known | `model_used[var]` names the winner (`:3617`), and `metrics` holds all attempts' *errors* |

What is actually true, and is the real defect **[V]**: we retain each model's
**error** and none of its **prediction**. `ModelMetrics`
(`forecasting.py:90-119`) has no forecast field, and
`ForecastResult.forecasts` is `{variable: {horizon: value}}` — a single number
per variable (`:128`). So the attempt list can say *how wrong* each model was
and cannot say *what each model said*.

### I2. BMA between-model variance is identically zero **[V]**

`compute_bma_between_model_std` (`prediction_aggregator.py:465`) intends to
compute `Σ w_i (fc_i − μ)²` across models. Its loop (`:504-514`) reads

```python
fc_var = forecasts.get(variable, {})
fc_val = fc_var.get(horizon)
model_forecasts[m.model_name] = fc_val
```

`forecasts` is the **aggregate** dict — one value per variable/horizon — so
every model is assigned the *same* number. Then `μ` is the same weighted
average, every `(fc_i − μ)²` is exactly `0`, and the function returns `0.0`.
It cannot return anything else.

Measured **[V]**, two fitted models with RMSE 1.0 and 3.0:

```
forecasts = {close: {5d: 110.0}}  ->  between_model_std = 0.0
forecasts = {close: {5d: 999.0}}  ->  between_model_std = 0.0
```

The value does not depend on the forecast at all. Consequence: at
`prediction_aggregator.py:3234` the tag is
`interval_source = "rmse+bma" if _bma_std > 0 else "rmse"`, so **`"rmse+bma"`
is unreachable** and the BMA widening term is always zero. The Method-6
capability described in `beyond-bands-full-implementation-plan.md` is inert.

### I2b. Ensemble weights are computed, reported, and never applied **[V]**

`compute_ensemble_weights` produces genuine inverse-RMSE weights, and
`run_prediction_aggregation` threads them through IC feedback, prediction-log
feedback, survival-aware mode blending and regime blending (`:2848-2896`). But
the point forecast never receives them:

- `aggregate_forecasts` (`:1053-1112`) copies the winner's values verbatim,
  blending only a forward-pass value at `1d`;
- the one use of a weight per variable, `model_weight` (`:3037`), is passed to
  `HorizonPrediction(ensemble_weight=…)` (`:3632`) for **display only**.

Measured **[V]**: weights `{kalman: 0.75, tree_ensemble: 0.25}` computed, three
modules of weighting applied — and the aggregate is still `110.0`, the winner's
value. So `ensemble_weights`, `module_contributions` and `ensemble_weight` are
*decorative*: they describe a combination that never happens.

### I2c. `metrics` is a flat cross-variable list **[V]**

`ForecastResult.metrics` is `list[ModelMetrics]` with a `variable` field
(`:146`), not `{variable: [metrics]}`. Every consumer that wants per-variable
model comparison must filter by name — which is how the BMA loop above came to
iterate all variables' metrics while looking up a single variable's forecast.

### I2d. The aggregator's contract is a 16-kwarg optional bundle **[V]**

`run_prediction_aggregation` (`:2736-2763`) accepts `mc_result`,
`conformal_result`, `dual_regime_result`, `copula_result`, `dtw_result`,
`granger_result`, `shap_result`, `walk_forward_result`,
`feature_selection_result`, `event_calendar_result`, `macro_quadrant_label`,
`fundamental_fair_value`, `scenario_result`, `signal_ic_result`,
`prediction_log_summary`, `mode_weights` — each "present or absent". One input
per *module* means the contract is the module list, so a new modifier must edit
the signature rather than register itself.

### I2e. `n_real_obs` is recorded and never gates **[V]** — the worst one

- Produced: `prediction_ledger.py:158` (`estimate_n_real_obs`), written at
  `:414` as `n_real_obs` plus `:415` `n_real_obs_method`.
- Consumers: `grep -rn 'n_real_obs' operator1/models/ operator1/analysis/
  operator1/report/` returns **nothing**.

The same illusion exists one layer up: `ModelMetrics.n_train`/`n_test`
(`forecasting.py:97-98`) are **row counts**, so a model reports training on ~500
observations when the series behind it holds 8 filings. Two independent layers
therefore describe statistical power they do not have.

### I4. Convention coupling: one 500+ column frame, no typed contract **[V]**

Already established in `ARCHITECTURE-THEORY-AND-ROOT-PROBLEM.md` §2.3. It is
restated here because it is the *cause* of the concrete defect found this
session (PART 2, D0): a load-bearing value read by two call sites from a column
no writer produces, and nothing failed for the months it was live.

### I5. Dead-read class: a name is read, nothing writes it **[V]**

Instances found so far: `return_5d` (two sites in `hedge_fund/engine.py`),
`news_sentiment_score` (vanity; fixed earlier), `share_buybacks` (vanity; fixed
earlier). A scan of `cache[...]` reads against assignments across all 210
non-test Python files currently leaves **2 candidates, both false positives**
(`six_proxy_est_operating_cf`, `six_proxy_total_shareholder_return` are written
through `_set_with_confidence(cache, name, ...)`). So the class is real but
currently empty — the scan is the deliverable, not a fix list.

### I6. Mutation discipline is implicit **[V]**

`derived_variables.py` has **0** `inplace=True`, which is good. But there are
**35** `cache.copy()` sites across `operator1/` — copies are used where a
declared read-only contract would be checkable instead.

### I7. Per-model observability is new and shallow **[V]**

`operator1/model_run_log.py` provides `record_run`, `record_failure`,
`read_runs`, `summarise`, `clear`, appending to `cache/model_runs.jsonl`. It is
wired into `model_probe` only. The 46 sub-stages and the per-variable cascade do
not emit structured rows, so stage timing is still prose in logs.

### I8. No cross-sectional normalization primitive **[V]**

`compute_feature_normalization` (`features/feature_normalization.py:55`)
produces rolling z-scores, rolling percentile ranks and 21d changes — all
time-series shapes. There is no reusable "rank/score this value against peers on
this date" helper, which is why FH sector ranges had to be hand-built and why
`CSZFillna`-style peer-relative filling does not exist.

### I9. Preprocessing has no fit/replay contract **[V]**

Normalization uses **rolling** windows (`:84-90`), so it is leak-free by
construction — a genuinely good property. But there is no `fit()` on a training
segment and no persisted state replayed at inference, so "the transform that was
fitted" and "the transform applied later" cannot be compared or pinned.

### I10. No group-then-reduce seam **[V]**

`run_forecasting` performs fitting, selection and assembly in one pass over
variables. There is no data structure that holds `{(variable, model, window):
prediction}` before a reduction step — which is exactly what Qlib's
`Group`/`RollingGroup` + `Ensemble` provide.---

## PART 2 — What Qlib offers, ranked by benefit

### D0. What was already taken this session **[V]**

`hedge_fund/engine.py` read `forecast_result.forecasts["return_5d"]` at two
sites (`_compute_position_signal`, and the fusion `_main_signal`). **No writer
produces `forecasts["return_5d"]`** — it is a derived cache column
(`features/derived_variables.py:307`, `close.pct_change(5, fill_method=None)`),
the survival tiers list only `close`/`return_1d`, and `_init_extra_vars` admits
no `return_*` prefix. Consequences, both live before the fix:

- alpha was permanently `0.0`, so the position signal always fell through to the
  hardcoded `_grade_alpha` table — a "prediction" that was a constant lookup;
- fusion received `main_position_signal=0.0` on every run.

Fixed by `_derive_forward_alpha(forecast_result, cache, horizon)`, which derives
the forward return from the `close` forecast (`fwd_close / last_close - 1`) and
returns `None` — never `0.0` — when it genuinely cannot measure, so "unknown"
stays distinguishable from "flat".

Tests: `tests/test_position_signal_alpha.py`, 6 cases. Negative control run
against the old behaviour: **4 of 6 fail** (`Obtained: None`, `Expected: 0.3`),
so the tests are not vacuous.

### D1. Group → reduce before ensembling (`model/ens/group.py`) — fixes I1, I2, I10

Qlib keeps every model's output addressable as a tuple key
`{(A, B, R): things}`, groups it to `{(A, B): {R: things}}`, then reduces each
group with an `Ensemble`. The grouping and the reduction are separate objects.

Adopt the **structure**, not the code **[D]**: Qlib's keys are tuples and its
values are DataFrames; ours are variables and small dicts, so a typed structure
is better than a generic dict-of-dict.

```
CascadeOutcome            # per variable, all attempts retained
  variable: str
  attempts: list[ModelAttempt]   # name, forecast{horizon: float}, rmse, n_obs, seconds, ok, error
  selected: str                  # the cascade's choice, recorded not assumed
```

This makes three things possible that are impossible today: honest BMA (variance
across the models' *actual* forecasts, once `ModelMetrics` carries them), the
question "would LSTM have won here?" as a query over the retained attempts, and
a cost/accuracy frontier per variable. Note the attempts already exist — only
their forecast *values* are missing (I1).

### D2. `RollingEnsemble`'s duplicate rule (`ens/ensemble.py`) — small, precise

```python
artifact = artifact[~artifact.index.duplicated(keep="last")]
```

"Latest prediction wins per key, after sorting by datetime." Our ledger is
append-only and idempotent on `(run_id, variable, horizon)`. Adopting this rule
gives re-scored runs a defined reconciliation instead of an implicit one.

### D3. Three data keys: `raw` / `infer` / `learn` (`dataset/handler.py`) — fixes I4, I5

`DataHandlerLP` exposes one frame under three declared roles (`DK_R`, `DK_I`,
`DK_L`) via `ATTR_MAP`, and `fetch(..., data_key=...)` selects one. Processors
for learning and for inference are separate lists.

Adopt the concept **[D]**: a declared role per column means a diagnostic
(`is_missing_*`, `interp_confidence_*`) can never enter a model by accident, and
a missing *required* input becomes a loud contract failure instead of a silent
`{}` — which is exactly the `return_5d` failure mode. This is the strongest
structural answer to I4/I5 available in Qlib, and it does not require replacing
the DataFrame.

### D4. `Processor`: `fit` / `readonly` / `is_for_infer` (`dataset/processor.py`) — fixes I6, I9

The contract that matters for us is the **leakage guard expressed as a type**:
`DropnaLabel.is_for_infer()` returns `False` with the reason *"the samples are
dropped according to label"*. `readonly()` lets the handler skip a defensive
copy — the principled replacement for our 35 hand-rolled `cache.copy()` sites.

Adopt for our transform modules **[D]**: `is_for_infer()` immediately answers
"may this run in a backtest that ends today?" — the question the F1/F1b/F1c
look-ahead findings kept re-asking.

### D5. `fit_start_time` / `fit_end_time` with the stated warning — fixes I9

Qlib's docstrings say it in the place a developer reads:
*"`fit_end_time` **must not** include any information from the test data!!!"*
Our equivalent rule is enforced by discipline across the PIT layer. Mirroring
the parameters (and that sentence) onto our normalization processors ties the
train-only fit to the same vocabulary we already use for `filing_date`.

### D6. Cross-sectional processors: `CSRankNorm`, `CSZScoreNorm`, `CSZFillna` — fixes I8

- `CSRankNorm`: `groupby("datetime").rank(pct=True)`, then `(· − 0.5) * 3.46` to
  unit std (the constants are explained in their docstring).
- `CSZScoreNorm`: per-date z-score, with a `robust` (median/MAD) variant.
- `CSZFillna`: fill a gap with the peer mean *on that date* rather than a global
  constant.

We built the FH equivalent by hand as sector reference ranges. These generalize
it, and `CSZFillna` is strictly better than a global fill for any peer-relative
feature.

### D7. `RobustZScoreNorm`: median / MAD×1.4826, clip ±3 — the cheapest accuracy win

Our rolling z-score is mean/std (`feature_normalization.py:84-86`). Financial
ratio series are fat-tailed, so mean/std is dragged by exactly the outliers the
score is meant to ignore. Median/MAD with a ±3 clip is one function change.

### D8. `ProcessInf` — a declared inf policy at the boundary

Replaces `±inf` with the column mean. We had a real MC importance-weight
overflow that published `nan`. A declared policy at the data boundary is cheap
insurance now that the exact fix (log-sum-exp) is in place.

### D9. Column *groups* instead of prefix allowlists — fixes part of I4

`get_group_columns(df, fields_group)` selects by a declared group, and
`DropCol`/`FilterCol` operate on groups. Our `_init_extra_vars` is a 40-line
prefix allowlist (`stage3_temporal.py`), the exact structure that let
`return_5d` fall through. Groups make exclusion declarative and testable.

### D10. `TimeInspector.logt` + recorder rows — fixes I7

`model_run_log.py` already has the shape. Extending it from `model_probe` into
the stage runner turns per-sub-stage timing into a query, which is what
`middleware-status-review.md` currently obtains by reading prose.

---

## PART 3 — What NOT to take, with reasons

| Item | Why not |
|---|---|
| `init_instance_by_config` (string → class) | A refactor can silently select the wrong class. Our `registry.py` deliberately uses callables for this reason; keep it. |
| Backtest / portfolio simulation | No orders, no universe, one company. Re-litigating this wastes effort. |
| `TrainerRM`, MongoDB task pool, `call_in_subproc` | One company, one box, synchronous. |
| Qlib's tuple-keyed generic `Group` as written | We want typed structures, not dict-of-dict-of-DataFrame. Take the concept, not the implementation. |
| `AverageEnsemble`'s normalize-then-concat | It standardizes cross-sectionally before averaging, which assumes many instruments per date. We analyse one company. |---

## PART 4 — Execution order, with a gate per item

Ordered by benefit per unit of risk. Each item is independently revertible, and
each has a gate that is a measurement rather than an opinion.

| # | Item | Gate |
|---|---|---|
| 1 | **`n_real_obs` gates metrics** (I2e) | Metrics computed only where `n_real_obs >= 20`; the 114-record seeded ledger reports the excluded count explicitly, never silently |
| 2 | **Per-model forecast values + group/reduce** (D1, I1, I2, I2c) | `ModelMetrics` carries each model's forecast; `between_model_std > 0` for models that disagree (measured today: always exactly 0.0); a completed run answers "what did each model say?" |
| 3 | **Data keys `raw`/`infer`/`learn`** (D3, I4, I5) | A scan that reads a model input under the wrong key fails; a `return_5d`-class read fails at the boundary instead of returning `{}` |
| 4 | **`readonly()` / `is_for_infer()`** (D4, I6, I9) | Copy count measurably drops; a label-dropping processor reports `is_for_infer() == False` |
| 5 | **`RobustZScoreNorm` sibling** (D7) | Before/after on the same cache: outlier-sensitive columns change, flat columns are byte-identical |
| 6 | **Cross-sectional helpers** (D6, I8) | FH sector scoring reproduces today's numbers through the helper (equivalence, not replacement) |
| 7 | **`ProcessInf` at the boundary** (D8) | An `inf`-seeded fixture is normalised, not published as `nan` |
| 8 | **Column groups for `_init_extra_vars`** (D9) | The current 40-line allowlist is reproduced exactly as a group declaration, then tested for set equality |
| 9 | **Recorder rows in the stage runner** (D10, I7) | `cache/model_runs.jsonl` gains sub-stage rows; `summarise()` answers per-stage timing |
| 10 | **`RollingEnsemble` dedup rule** (D2) | Re-scoring the same ledger twice leaves one effective record per key |

Items 1-3 are the ones that change what the app can *know*. Items 4-10 are
hygiene and accuracy; they matter, but none of them fixes a false claim.

---

## PART 5 — The consolidation question, answered with measurement

**Should the scoring modules be merged, the way the cache modules were?**

No. The cache consolidation was justified by a specific fact: five modules did
**one job** split five ways, and all 58 top-level bodies were proven
**byte-identical** to their originals before the originals were deleted. Merging
there removed duplicate copies of one rule.

The scoring modules are not that. **[V]** measured this session:

| Module | Lines | What it actually does |
|---|---|---|
| `clients/supplement.py` | 564 | **Profile enrichment** (OpenFIGI/Euronext/JPX/TWSE/B3/Santiago). Zero scoring references. |
| `features/news_sentiment.py` | 897 | Text → sentiment score (VADER/LLM) |
| `features/conflict_risk.py` | 1,459 | Geopolitical intensity index (UCDP/GDELT/INFORM) |
| `analysis/vanity.py` | 694 | Capital-allocation quality |
| `models/financial_health.py` | 1,577 | Ratio-based tier scoring |

Different inputs, different maths, different cadence, different dependencies
(network clients vs NLP vs geopol feeds). Merging them produces a ~5,200-line
module and would make the deliberately-deferred items in
`scoring-remediation-plan.md` (FinBERT licence gate, INFORM restructure)
unschedulable inside a monolith.

**What *is* duplicated is wiring, not maths** **[V]**: `news_sentiment` and
`conflict_risk` are imported from three places — `main.py`,
`backtest_runner.py`, and `monitoring/model_tests.py`. That is a facade problem,
not a file-layout problem. One thin scoring facade removes the triple wiring and
leaves each module owning its own mathematics.

---

## PART 6 — Verified state of this document's claims

Everything above was checked in the working copy at
`/home/manem/Downloads/whatisyourname-main`, branch
`feature/hygiene-typecheck-loop-closure`:

- `ruff check .` → **All checks passed!**
- `ruff format --check .` → **515 files already formatted**
- `tests/test_position_signal_alpha.py` → 6 passed; negative control against the
  pre-fix behaviour → 4 failed (proof the tests are not vacuous)

Deliberately not claimed: this document does **not** assert that any of items
1-10 is implemented. Only D0 is implemented.