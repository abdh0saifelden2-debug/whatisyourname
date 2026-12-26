# Plan: per-model forecast values, so the ensemble can be real

*2026-12-12. Status: PLAN — not implemented. **[V]** = verified this session with
the measurement shown; **[D]** = design decision with its reason.*

Fixes `I1`, `I2`, `I2b`, `I2c` of `plans/qlib-patterns-adoption-round-2.md` and
implements `D1` of that document. Item 2 of its PART 4 execution order.

---

## PART 0 — The defect, in one paragraph

`_forecast_single_variable` retains **every** model attempt in `metrics_list`
(each with `mae`, `rmse`, `n_train`, `n_test`, `fitted`, `error`), and
`ModelMetrics` (`forecasting.py:90-119`) has **no field for the forecast value**.
`ForecastResult.forecasts` is `{variable: {horizon: value}}` — one number per
variable (`:128`). So the pipeline records **how wrong each model was** and not
**what each model said**. Two consumers are broken by that gap:

1. `compute_bma_between_model_std` (`prediction_aggregator.py:465`) reads
   `forecasts.get(variable)` inside its per-model loop, so every model is
   assigned the same number, `Σw(fcᵢ−μ)²` is exactly `0`, and the function
   returns `0.0` — measured identically for forecast values 110.0 and 999.0.
   Therefore `interval_source = "rmse+bma" if _bma_std > 0 else "rmse"`
   (`:3234`) is **unreachable**.
2. `ensemble_weights` is computed, then threaded through four weighting
   transformations, and never multiplies a forecast:
   `aggregate_forecasts` (`:1053-1112`) returns the winner's values verbatim,
   and the sole per-variable weight use (`:3037` → `:3632`) is for display.

This plan closes the gap at its source: put each model's forecast on the record
that already exists.

---

## PART 1 — Why this is smaller than it looks

Every model already returns the forecast alongside its metrics **[V]**:

```python
def fit_kalman(series, n_forecast=1) -> tuple[np.ndarray | None, ModelMetrics]:
    ...
    return np.array(forecasts), metrics  # forecast is in hand
    ...
    return None, metrics  # failure path
```

Verified for the whole family: `fit_kalman`, `fit_ets`, `fit_garch`,
`fit_var`, `fit_lstm`, `fit_tree_ensemble`, `fit_baseline`,
`fit_particle_filter`, `fit_transformer`, `fit_distributional`. In the cascade
the values are already bound to `fcast` when `metrics_list.append(met)` runs
(`:2802`, `:2817`, `:2837`, `:2855`).

So the change is: **add one field, populate it where the forecast is already in
scope, and give the two broken consumers a real source.** No model is rewritten.

---

## PART 2 — Every file that changes, and exactly how

### 2.1 `operator1/models/forecasting.py:90-119` — `ModelMetrics`

Add one field, last, so all positional/keyword construction keeps working
**[V]** (`ModelMetrics` is constructed 44 times, 21 in this file):

```python
    # Per-horizon point forecast this model produced, before any ensemble is
    # applied. `forecasts` on ForecastResult holds only the WINNER's value, so
    # without this field a model's prediction is unrecoverable from a run.
    # {horizon_label: value}; empty when the model did not run.
    forecast: dict[str, float] = field(default_factory=dict)
```

`dict` rather than a bare float **[D]**: the cascade forecasts `max(HORIZONS)`
steps once and slices per horizon (`:2772-2773`), so storing the horizon dict
lets BMA compare models **per horizon** instead of per variable.

### 2.2 `operator1/models/forecasting.py` — populate it

The horizon slicing is already duplicated in the loop; extract it once and use
it for both the metrics record and (where applicable) the result:

```python
def _horizon_values(forecast: np.ndarray | None) -> dict[str, float]:
    """Slice a fitted forecast array to the horizon labels."""
    if forecast is None or len(forecast) == 0:
        return {}
    return {label: float(forecast[min(h - 1, len(forecast) - 1)]) for label, h in HORIZONS.items()}
```

Then at each construction site where a forecast exists, add
`met.forecast = _horizon_values(fcast)`:

| Site | Append line (verified) | Forecast in scope |
|---|---|---|
| fast ensemble (tier3+) | `2749` | `fcast` |
| fast-path baseline fallback | `2764` | `fcast` |
| Kalman (incl. `kalman_per_regime`) | `2802` | `fcast` |
| VAR | `2817` | `fcast` |
| tree ensemble | (same block, `best_forecast` branch) | `fcast` |
| baseline | `2855` | `fcast` |
| burnout refit | `:2877` sets the name; assign `met.forecast` there | `burnout_fcast` |
| GARCH (volatility) | `3155` | `garch_fcast` |
| GARCH-MIDAS | `3186` | `_midas_fcast` |
| HAR-RV | after `:3219` block | `_har_fcast` |
| batched LSTM | `3638` | `_lf` (per-variable dict) |
| global LightGBM | `3669` | `_gf` (per-variable dict) |
| deferred distributional | `3717` | via `_fit_dist_one` (2.3) |
| particle filter | `3753` | `_pt_fcast` |
| `stage6_ensemble.py:55` | constructed by the stage | set there |

Exact per-site edit is mechanical: one assignment immediately after each
`metrics_list.append(met)` / `result.metrics.append(met)`, using the variable
that is already in scope. **No signature changes.**

### 2.3 `_fit_dist_one` (`:3690-3697`) — return both halves

Currently it returns only a `ModelMetrics` or `None`, discarding the forecast:

```python
def _fit_dist_one(args):
    _dv, _ddf = args
    _dfcast, _dmet = fit_distributional(_ddf, _dv, random_state=random_state)
    _dmet.variable = _dv
    return _dmet if _dmet.fitted else None
```

Change to set `_dmet.forecast = _horizon_values(_dfcast)` before returning, so
the parallel path carries the value too.

### 2.4 `operator1/models/prediction_aggregator.py` — the two consumers

**(a) `compute_bma_between_model_std`: read the model's own forecast.**

Replace the loop body (`:504-514`) with a lookup of `m.forecast`:

```python
    model_forecasts: dict[str, float] = {}
    for m in metrics:
        if not m.fitted or m.model_name not in base_weights:
            continue
        if m.variable != variable:
            continue
        fc_val = (m.forecast or {}).get(horizon)
        if fc_val is not None and not math.isnan(fc_val):
            model_forecasts[m.model_name] = float(fc_val)
```

The `forecasts` parameter becomes unused for this purpose **[D]**: keep it in
the signature for call-site compatibility but stop reading it, and say so in the
docstring. Gate unchanged (`len(model_forecasts) < 2` → 0.0), so behaviour is
**unchanged** whenever a run has fewer than two models with a recorded forecast
— which is every run until 2.2 lands. This is what makes the two steps safely
separable.

**(b) `aggregate_forecasts`: apply the weights when they can be applied.**

New optional parameter, defaulting to today's behaviour:

```python
def aggregate_forecasts(
    forecast_result: ForecastResult,
    forward_pass_result: Any = None,
    ensemble_weights: dict[str, float] | None = None,
) -> dict[str, dict[str, float]]:
```

When `ensemble_weights` is provided **and** at least two models recorded a
forecast for that variable, the aggregated value becomes the weighted mean of
the models' own forecasts; otherwise the winner's value is used exactly as
today. The 70/30 forward-pass blend at `1d` (`:1100-1105`) is applied
**after** the weighting, preserving its existing meaning.

Call site (`:2926`) passes `result.ensemble_weights`.

**[D] Why opt-in rather than always-on:** a weighted mean is a *modelling*
change with a measurable accuracy effect. Making it depend on data that does not
exist yet (2.2 not shipped) means shipping 2.2 without 2.4(b) is a pure
data-capture change with **zero** output difference — verifiable by comparing
published profiles before and after.

### 2.5 Files that do **not** change **[V]**

| File | Why |
|---|---|
| `models/monte_carlo.py`, `conformal.py`, `copula.py`, `recursive_aggregator.py` | read `forecasts`/`residuals`, never `metrics[].forecast` |
| `models/forecasting.py` `save_predictions`, `report/*` | serialise `forecasts`, `metrics` is pickled as-is; a new field is additive |
| `stages/stage6_ensemble.py` | one construction site (2.2 table), no logic change |
| `monitoring/prediction_ledger.py` | records `point` from `pred_result.predictions`, not from `metrics` |

---

## PART 3 — Ripple analysis

### R1. Pickle compatibility **[V]**

`ForwardPassResult.__getstate__`/`__setstate__` (`:4980-4995`) exist because
`model_states` do not survive pickling. `ModelMetrics` is a plain dataclass with
defaults, so a new defaulted field is forward- and backward-compatible: an old
checkpoint unpickles with `forecast = {}` (the field default), and a new one
loads in old code only if that code ignores unknown attributes — dataclasses
raise on unexpected kwargs at *construction*, not on load, so a stale
`PipelineState` still loads. Verify with a round-trip test rather than
asserting it.

### R2. `ensemble_weight` display value could change **[D]**

`model_weight = result.ensemble_weights.get(model_name, 0.0)` (`:3037`) is
unchanged, but once 2.4(b) lands the *number* it displays will finally match the
arithmetic. That is the fix; a test should pin that the displayed weight equals
the share the forecast actually received.

### R3. BMA widening becomes real → intervals widen for disagreeing models **[D]**

This is the intended change and it **moves published numbers**: where
`_bma_std` was 0.0 it can now be positive, which widens RMSE bands via
`compute_uncertainty_bands(..., between_model_std=…)`. Consequence:
`interval_source` gains `"rmse+bma"`, `mean_width` rises, `coverage` rises. It
must be measured, not assumed — the gate for 2.4(a) is a before/after on the
same cache, and `plans/fix-interval-abs-cap-collapse-and-inversion.md` R7's
warning applies: note the change in `profile["meta"]` so runs are comparable.

### R4. Where weights come from is unchanged **[V]**

`compute_ensemble_weights` keys on `model_name` and collapses to the best RMSE
per name (`:441-442`). With per-horizon forecasts, two variables can still share
a name; the weighting remains per **model**, which is what the aggregator wants.
Multi-variable models (batched LSTM, global LightGBM) therefore need the
**per-variable** forecast inside their own `ModelMetrics` — which the table in
2.2 specifies (`_lf`/`_gf` are per-variable dicts).

### R5. `n_train`/`n_test` remain row counts **[D]**

Not fixed here. `ModelMetrics.n_train` is the *row* count, so a model still
reports ~500 observations for a series backed by 8 filings. That is
`qlib-patterns-adoption-round-2.md` I2e and is deliberately **out of scope** so
this change stays narrow; recorded again so it is not lost.

### R6. Two documented capabilities become testable **[D]**

Once values exist, "would LSTM have won here?" and "how wide should disagreement
make the band?" become answerable from a completed run. No claim is made that
either answer is favourable — only that they stop being unanswerable.

---

## PART 4 — Execution order, each step gated

| # | Step | Gate |
|---|---|---|
| 1 | Add `ModelMetrics.forecast` + `_horizon_values` | module imports; `pytest tests/test_phase6_forecasting.py -q` unchanged |
| 2 | Populate at the 14 sites (2.2 + 2.3) | a run records ≥1 forecast per attempted model; `metrics` pickle round-trip keeps the field |
| 3 | Switch BMA to read `m.forecast` (2.4a) | **before/after: identical numbers** (nothing populates the field in the old data path) until step 2 is in the same build; with step 2, `between_model_std > 0` for two disagreeing models — the F1 measurement flips from 0.0 |
| 4 | `aggregate_forecasts(ensemble_weights=…)` (2.4b) | with no weights passed, output byte-identical to today; with weights, equals the weighted mean |
| 5 | Wire the call site (`:2926`) | the Accuracy page and profiles report the weighted value; `profile["meta"]` records the change |

Steps 1-2 are **output-neutral** and must be provable as such: capture a profile
before and after and compare. Step 3 changes BMA only where data now exists.
Step 4 is the one visible modelling change and is separately revertible.

---

## PART 5 — Verification

```bash
.venv/bin/python -c "import operator1.models.forecasting, operator1.models.prediction_aggregator"

# the F1 reproduction must flip from 0.0 to non-zero
.venv/bin/python -m pytest tests/test_phase6_forecasting.py tests/test_phase6_prediction_aggregator.py -q

# output-neutrality of steps 1-2
git stash && .venv/bin/python main.py --market ca_sedar --company AAPL --years 2.0 \
    --skip-models --output-dir /tmp/op1_before >/dev/null && git stash pop
# (or compare the committed profile JSON, which is the durable artifact)

ruff check . && ruff format --check .
.venv/bin/python -m pytest tests/ -q
```

Acceptance criteria:

1. For every attempted model that produced a forecast, `ModelMetrics.forecast`
   is non-empty and equals the horizon slice the cascade would have used.
2. `compute_bma_between_model_std` returns **non-zero** for two fitted models
   whose forecasts differ — the exact case that returns `0.0` today.
3. With `ensemble_weights=None`, `aggregate_forecasts` is byte-identical to the
   pre-change implementation on the same `ForecastResult`.
4. A pickled `ForecastResult` from before the change still loads.

---

## PART 6 — What this plan does NOT do

- It does not change any model's fitting, selection, or error metrics.
- It does not alter `model_used` (the cascade still picks one winner) — the
  weighted mean is an *aggregation* change, not a selection change.
- It does not fix `n_real_obs` gating (R5) or any other item from
  `qlib-patterns-adoption-round-2.md`.
- It does not change the `1d` forward-pass blend's meaning (applied after).---

## PART 7 — Implementation record (2026-12-12)

**Steps 1-2 are IMPLEMENTED and verified. Steps 3-5 are NOT started.**

### What landed

| Change | Location |
|---|---|
| `ModelMetrics.forecast: dict[str, float]` (defaulted, appended last) | `forecasting.py:121-129` |
| `_horizon_values(forecast)` — the slicing rule in one place | `forecasting.py` helper block |
| Population at every site that has a forecast in scope | `2779`, `2795`, `2834`, `2849`, `2870`, `2889`, `2919`, `3197`, `3229`, `3687`, `3719`, `3802` |
| `_fit_dist_one` keeps the distributional forecast | `forecasting.py:3744` |
| `forecast=dict(_lf)` / `dict(_gf)` on the batched models | `3687`, `3719` |

### Deviation from the plan, found while implementing

The plan listed the burnout refit as "assign `met.forecast` there". Implementing
it revealed that `best_metrics` is **already one of the entries** extended into
`result.metrics` (`:3428 result.metrics.extend(raw["metrics_list"])`), so
appending `burnout_met` again would double-count that model in every consumer
that walks the list. The field is therefore set **without** appending, and the
reason is recorded in the code.

`HAR-RV` creates no `ModelMetrics` at all (it writes
`result.forecasts["volatility_har"]` directly, `:3259-3263`), so there is no
record to populate. Not invented — recorded as a known gap.

### Verification

**Output-neutral, proven by comparison.** A fixed synthetic input was run
through `run_forecasting` on the current tree and on the pre-change tree
(`git stash`), printing every published forecast to 12 decimal places:

```
diff before.txt after.txt  ->  IDENTICAL
```

So steps 1-2 change no published number, exactly as the plan required.

**Populated, measured.** The same run now reports a forecast per attempt, and
the models disagree — which is the signal BMA needs:

```
garch            {1d:0.0098, 5d:0.0098, ...}
baseline_ema     {1d:109.4975, ...}
global_lightgbm  {1d:109.6779, 5d:109.2798, 21d:108.5240, 252d:104.8868}
distributional   {1d:107.2605, ...}
```

**Tests:** `tests/test_model_forecast_values.py`, 8 cases. Negative control run
by removing **only** the population calls (helper kept): the run-level test
fails with `no model attempt recorded a forecast`, so it pins the fix rather
than the field.

**Gates:** `ruff check .` → All checks passed; `ruff format --check .` → 519
files already formatted; `tests/test_phase6_forecasting.py` green.

### What steps 3-5 still owe

`compute_bma_between_model_std` still reads `forecasts.get(variable)` and still
returns `0.0`; `aggregate_forecasts` still ignores `ensemble_weights`. The data
now exists to fix both, and those two are the changes that **move published
numbers** — they need the before/after gate in PART 5 before being enabled.