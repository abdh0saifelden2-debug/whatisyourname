# Plan: fix `global_lightgbm` (M2) — per-series normalisation

*2026-12-12. Status: PLAN. **[V]** = measured this session; **[D]** = decision with
a reason. Seventh entry through the `plans/model-quality-ledger.md` procedure.*

M2 is the second model with **measured** evidence of being wrong (M1 being the
ensemble). Unlike M1, it has no plan yet.

---

## PART 0 — The defect, isolated in three steps

### Step 0.1: the symptom **[V]**

Same run, `global_lightgbm`'s 5-day forecast against each target's last actual:

| target | last actual | lgbm 5d | ratio |
|---|---|---|---|
| `close` | 83.8806 | **-198413.81** | **-2365.4** |
| `revenue` | 1.20e9 | 1.185e9 | 0.988 (accurate) |
| `fcf_yield` | 0.0400 | **22195.62** | **554890.4** |

### Step 0.2: the model is wrong, not the horizon scaling **[V]**

The code computes `forecast[h] = last_actual + (base_pred − last_actual) * sqrt(h)`
(`forecasting.py:2730`). Inverting that to recover `base_pred`:

| target | actual | implied `base_pred` | `base_pred / actual` |
|---|---|---|---|
| `close` | 83.88 | **-88686.98** | **-1057.3** |
| `revenue` | 1.20e9 | 1.193e9 | 0.99 |
| `fcf_yield` | 0.0400 | **9926.20** | **248155.1** |

So the regression itself emits values three to six orders of magnitude off. The
`sqrt(h)` step then amplifies the error further (`close` would reach **-1.4e6** at
252d). **[D] Two defects, and the second only matters because of the first** — the
horizon scaling is a legitimate design (a drift scaled by √time), but it multiplies
whatever the model gives, so a wrong base compounds.

### Step 0.3: root cause — one pooled regression across 10 orders of magnitude **[V]**

`_fit_global_lightgbm` builds **one** stacked frame with `var_id` as a categorical
feature and fits **one** `LGBMRegressor` on raw levels:

```
             count          mean           std
var_id
close          337  9.884966e+01  1.045671e+01
revenue        337  1.115789e+09  4.883597e+07
fcf_yield      337  3.578947e-02  2.441798e-03

                  lag_1  rolling_mean_21      var_mean
close       9.891498e+01     9.958771e+01  1.036975e+02
revenue     1.115288e+09     1.110276e+09  1.057644e+09
fcf_yield   3.576441e-02     3.551378e-02  3.288221e-02
```

Both the **target** and every **feature** are raw levels. A squared-error
objective is dominated by `revenue` (~1e9): the tree splits on revenue-sized
thresholds, and for `close` (~1e2) and `fcf_yield` (~4e-2) those splits
extrapolate outside the training range without bound. LightGBM's leaf values are
averages of the training targets that landed in the leaf, and when the query
point is unlike anything in a leaf, the output is arbitrary — here, negative and
enormous.

---

## PART 1 — What the donors actually do

The plan cites **Nixtla/mlforecast + M5 Kaggle winners**. The M5 winner pattern is
precisely relevant and we implemented only half of it.

| Donor | Mechanism | Ours |
|---|---|---|
| `mlforecast` `GlobalForecastingModel` | one model across series, with **`differences` / `scaler` transforms applied per series before pooling** | **missing** — raw levels pooled |
| M5 winners | one global model, but targets are **sales in comparable units** (or normalised), plus per-series scaling | **missing** |
| `hierarchicalforecast` | reconciles *aggregated* levels; assumes comparable scales | n/a here |

**[D] The essential distinction:** pooling is legitimate **only when the series
share a scale**. M5's series are all "units of a product", so pooling works. Our
`available_vars` mixes a price (~1e2), a currency amount (~1e9) and a ratio
(~4e-2). Pooling across those is a **category error**, not a tuning problem.

---

## PART 2 — The fix: normalise per series, predict, invert

### 2.1 Changes, in order

1. **Per-series standardisation before pooling** — for each variable, z-score the
   series using its own trailing mean/std, and build lag/rolling features from the
   **normalised** series. `var_id` stays as the categorical.
2. **A per-series scale record** — store `(center, scale)` per variable so
   predictions can be inverted.
3. **Invert after prediction** — `level = center + scale * normalised_pred`, then
   apply the existing `sqrt(h)` drift as before.
4. **Guard the output** — a sanity bound per variable, and **a finite RMSE** so
   the model can enter (or be excluded from) weighting honestly. Currently
   `rmse=nan`, which hides it from `compute_ensemble_weights`.

**[D] Why z-score and not min-max:** the series are non-stationary trends; a
trailing z-score keeps the normalised space roughly stationary and is already this
repo's idiom (`_zscore_63d`, `feature_classifier.py:113`). Min-max would depend on
the extremes of the window.

**[D] Why not `objective='quantile'` or a log target:** a log transform is
equivalent for positive series but undefined for the returns series
(`return_1d` crosses zero). Z-score has no such domain problem.

### 2.2 The scale record must be a type, not two parallel dicts **[D]**

```python
@dataclass(frozen=True)
class SeriesScale:
    """Per-variable centre and spread used to normalise before pooling."""

    center: float
    scale: float

    def normalise(self, values: np.ndarray) -> np.ndarray: ...
    def invert(self, normalised: float) -> float: ...
```

A frozen dataclass makes "did we invert with the same scale we normalised with?"
a type-level question. Two parallel dicts would repeat the
`QUOTE_FIELDS`-duplicated class of defect.

### 2.3 What must NOT change

- `var_id` as a categorical, the lag set `[1,5,21,63]`, `rolling_mean_21`, the
  M5-style `var_mean` feature, `n_estimators=200`, `num_leaves=31`.
- The `sqrt(h)` horizon drift (`:2730`), once the base is correct.

---

## PART 3 — Ripple analysis

### R1. `rmse=nan` currently excludes it from weighting **[V]**

`compute_ensemble_weights` skips NaN RMSE (`:437`). So M2 has never influenced a
point forecast. **[D] Consequence for M1's plan:** the RMSE-finiteness filter is
what keeps this bug from entering the weighted mean — which is exactly why that
filter is load-bearing, and why fixing M2 *without* also keeping the filter would
introduce a new way for garbage to reach the output.

### R2. `n_forecast` param is used only for the 252d horizon **[V]**

`horizons_map["252d"] = min(n_forecast, 252)` (`:2701`). The rest are fixed. Not a
defect, but it means a short cache silently truncates only the longest horizon.

### R3. Second pass — what the first missed

- **`rolling_std_21` can be 0.0** for a constant segment (`:2664`, `:2719`),
  and a z-score with `scale=0` divides by zero. The normaliser must floor the
  scale, the same way `feature_normalization.py` clips with `EPSILON`.
- **The `i`-indexed `var_mean` uses expanding history** (`:2666`) while
  `rolling_mean_21` uses a 21-window. On the normalised series both are
  dimensionless, so the inconsistency becomes harmless — worth noting as a side
  benefit rather than a fix.
- **Minimum-length guard is `max_lag + 5` for training and `max_lag` for
  prediction** (`:2654`, `:2709`). After normalisation the prediction path also
  needs enough points to compute a *scale*; the guard must rise to whatever the
  scale window needs.

### R4. Third pass — still missing

- No test asserts `global_lightgbm`'s output is within any bound of the target.
  That is the test that would have caught this on day one, and it is the first
  thing the fix should add.
- The `except Exception` at `:2640-2644` catches only `ImportError` for lightgbm,
  but the caller wraps the whole block in `try/except Exception`
  (`forecasting.py:3656`), so a normalisation bug would be swallowed as
  "Global LightGBM failed". **[D] The new normalisation code must fail loudly in
  tests**, and the sanity bound should log rather than except.

---

## PART 4 — Execution order and gates

| # | Step | Gate |
|---|---|---|
| 1 | `SeriesScale` + `normalise`/`invert` helpers | round-trip: `invert(normalise(x)) == x` within float tolerance |
| 2 | Normalise features and target before pooling | the pooled frame's per-variable `target` means are all ≈0, stds ≈1 |
| 3 | Invert predictions to levels | `close` 5d within a sane bound of the last actual |
| 4 | Floor the scale (guard `scale=0`) | a constant segment does not produce inf/nan |
| 5 | Compute and report a **finite RMSE** | a real run shows a number, not nan |
| 6 | The bound test: every `global_lightgbm` forecast within e.g. ±10× of the last actual | **fails against current code** (2365×) and passes after |

Step 6 is the test that would have caught this, and it must fail before the fix.

---

## PART 5 — Verification

```bash
ruff check . && ruff format --check .

# the M2 reproduction: ratio must collapse from ~1e3 to ~1
.venv/bin/python - <<'PY'
import numpy as np, pandas as pd
from operator1.models.forecasting import run_forecasting
rng = np.random.default_rng(0)
idx = pd.date_range("2023-01-01", periods=400, freq="D")
ret = rng.normal(0, 0.012, 400)
cache = pd.DataFrame({
    "close": 100*np.exp(np.cumsum(ret)), "return_1d": ret,
    "revenue": np.linspace(1e9, 1.2e9, 400),
    "fcf_yield": np.linspace(0.03, 0.04, 400),
}, index=idx)
_, r = run_forecasting(cache, variables=["close","revenue","fcf_yield"],
                       extra_variables=["return_1d"], random_state=42, enable_burnout=False)
for v in ("close","revenue","fcf_yield"):
    actual = float(cache[v].dropna().iloc[-1])
    f = next((m.forecast['5d'] for m in r.metrics
              if m.model_name=="global_lightgbm" and m.variable==v), None)
    print(f"{v:<12} actual={actual:.4g}  lgbm={f:.4g}  ratio={f/actual:.4f}")
PY
# full suite -> CI
```

Acceptance criteria:

1. `invert(normalise(x)) == x` to float tolerance.
2. Every `global_lightgbm` forecast lands within **±10×** of the last actual for
   all three target magnitudes — versus 2365× and 554890× today.
3. `revenue`'s accuracy is **not degraded** (it is 0.988 today; it must stay
   within a few percent).
4. `rmse` becomes finite, so the model can be honestly weighted or excluded.
5. A constant series segment does not produce inf/nan.

---

## PART 6 — What this plan does NOT do

- It does not change the horizon drift formula, the lag set, or the LightGBM
  hyperparameters.
- It does not make `global_lightgbm` enter the ensemble weights. Fixing the
  output and *weighting* it are separate decisions; the finite-RMSE step only
  makes the question askable.
- It does not touch M1 (`plans/ensemble-real-f02-f03-plan.md`) or M4
  (`distributional` emitting a sigma under a level name).