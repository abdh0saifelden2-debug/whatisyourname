# Plan: M8 — VAR silently substitutes AR(1) and reports success

*2026-12-13. Rules 6 + 8: research → **comparison** → list → plan → implement.*

## PART 0 — Research (donor read at source)

**Donors named by the ledger:** `statsmodels.tsa.vector_ar` (already the dependency we
call via `statsmodels.tsa.api.VAR`), and Qlib's sparse-LASSO VAR
(`github-research-forecasting-speedup-v2`). Read at source: the `VAR` API surface we use
(`VAR(endog)`, `.fit(maxlags, ic="aic")`, `.k_ar`, `.forecast(y[-k_ar:], steps)`) and
`statsmodels.tsa.ar_model.AutoReg` for the fallback.

## PART 0.5 — COMPARISON: donor vs our code as it stood before the edit

*Required by rule 8. Our column is `operator1/models/forecasting.py` at `ccf8c7d` —
`fit_var` at :1140, `_fit_ar1_fallback` at :1246.*

| Aspect | Donor `statsmodels` | Ours, before the edit | Difference | Classification |
|---|---|---|---|---|
| Lag selection | `.fit(maxlags=..., ic="aic")` returns `.k_ar` | `maxlags=max(1, min(max_lag, len(train)//3))`, `ic="aic"`, **capped again** by using the *same* `lag_order` for the full refit | The refit cap is computed from `len(train)`, not `len(clean)`. `len(train)//3 < len(clean)//3`, so the full-data fit is capped more tightly than the donor would cap it. | **SUSPECT — measured below, found SAME lag; documented, not changed** |
| Model identity reported | n/a | `model_name = f"var(lag={full_lag})"`, others `"kalman"`, `"garch"`, `"baseline_ema"` | The lag — an *estimate per fit* — is in the model name. `compute_ensemble_weights` keys by `model_name`, so `var(lag=1)` and `var(lag=2)` would be weighted as two different models. | **DEFECT (naming)** — but see the measurement: I could not make it fire |
| Forecast extraction | `forecast[-k_ar:], steps=..)` → `(steps, k_vars)` | `forecast_arr[:, col_idx]` | Correct. | **CORRECT** |
| Validation | n/a | `forecast(train.values[-k_ar:], steps=len(test))` scored against the *whole* test block | A multi-step-ahead prediction scored against a multi-step horizon — legitimate, though it measures h-step accuracy for an h as long as the test window. | **DELIBERATE** |
| NaN handling | `VAR` requires finite endog | `data.dropna()` **drops rows from every column** | One missing value in any column discards that row for all columns. For a mixed-frequency frame this can silently remove much of the sample. | **ACCEPTABLE, worth noting** |
| **Fallback contract** | n/a | On any failure: `return _fit_ar1_fallback(clean, target_col, n_forecast, metrics)` | The returned metrics are the **AR(1)'s** — `model_name="ar1"`, and `error=None`. The VAR's failure reason is only in `logger.warning`. | **DEFECT (the main one)** |
| Fallback transparency | n/a | `metrics.error = msg` is set on the *parent* metrics object, then a **fresh** `ModelMetrics` is created in the fallback and returned | The reason is recorded on an object the caller never sees. | **DEFECT (same root)** |

**Two of my own claims tested and RETRACTED at this step** — which is what the comparison is
for:

1. *"`var(lag=1)` and `var(lag=2)` fragment ensemble weighting."* The mechanism is real
   (weighting keys on `model_name`), but I could not produce it: both fixtures selected a
   single lag across all targets (`var(lag=1)` and `var(lag=3)` respectively). Three distinct
   targets, one distinct name both times. So the defect is **latent and unproven**, not
   demonstrated — reported as such rather than asserted.
2. *"AR(1) is materially worse, so the substitution costs accuracy."* Measured on a target
   deliberately driven by another column (`target[t] = 0.7*driver[t-1] + 0.2*target[t-1] +
   noise`): VAR rmse **0.607030**, AR(1) rmse **0.617461** — a ratio of **1.02×**. Essentially
   identical. It would have been easy to write "the fallback destroys the multivariate
   benefit" and be wrong by two orders of magnitude in emphasis.

What survives the comparison is therefore a **transparency** defect, not an accuracy one:
the substitution is real, and the report says nothing about it.

## PART 1 — The defect, measured

Forcing VAR to fail (duplicate columns ⇒ *"2-th leading minor of the array is not positive
definite"*), a caller that only reads the returned metrics sees:

```
model_name = 'ar1'      <- the only signal
fitted     = True       <- True
error      = None       <- EMPTY: no reason recorded
forecasts  = [-0.0087  0.0444  0.0399]
```

and the cascade sets `model_failed_var=True` / `var_error=met.error` **only when `fcast is
None`**, which the fallback prevents. So from the cascade's point of view a successful VAR
was fitted. It was not: it was an AR(1) on one column.

**[D] Fix the reporting, not the model.** The fallback is a reasonable engineering choice
(1.02× worse in the measured case, and far better than no forecast). What is wrong is that
nothing says it happened.

## PART 2 — Listing

| # | File | Change |
|---|---|---|
| 1 | `forecasting.py` `_fit_ar1_fallback` | Accept and carry the parent's failure reason: add a `reason` parameter; record it on the returned metrics as `error` when supplied, and set `model_name="ar1_fallback"` so the name states it is a fallback. |
| 2 | `forecasting.py` `fit_var` | Pass the VAR failure reason into the fallback (both call sites). Keep `model_name` distinct from a clean `var(...)` fit. |
| 3 | `forecasting.py` `fit_var` | Use `len(clean)//3` for the refit cap so the full-data fit is not capped more tightly than the training fit. |
| 4 | `tests/test_var_fallback.py` (new) | The transparency contract: a forced VAR failure must produce a metrics record that says so, with the reason preserved and `model_name` naming the fallback. Plus a non-regression test that a successful VAR is still `var(lag=N)` with `error=None`. |

## PART 3 — Ripple analysis (iterated)

**Pass 1 — who reads `metrics.error` for VAR.** `[V]` The cascade reads
`met.error` into `var_error` only when `fcast is None`, and `model_diagnostics`
compares expected-vs-actual model names. Recording the reason on a *returned* record means
`var_error` can carry it on the fallback path too — which is the point.

**Pass 2 — does `model_name="ar1_fallback"` break the weighter?** `[V]`
`compute_ensemble_weights` keys by name and takes the min RMSE per name. Two outcomes:
`ar1` (no longer emitted) versus `ar1_fallback`. Nothing in the repo references the literal
`"ar1"`, so the rename is safe — verified by grep, not assumed.

**Pass 3 — the refit cap change.** `[V]` With `lag_order = min(max_lag, len(train)//3)` the
full fit could never exceed the training fit's cap, but the donor's intent is a cap on the
*available data*. Using `len(clean)//3` can only allow an equal or larger lag on the refit.
That changes the selected order only if AIC prefers it — which is the correct behaviour. A
test pins both routes on the same data.

**Pass 4 — `data.dropna()` on mixed columns.** `[V]` For the tier-1/2 mixed-frequency frames
this can drop rows, but changing it would alter the sample and therefore every published
number. **Out of scope**, recorded.

**Pass 5 — did anything new appear?** `[V]` `fit_var` is called from the cascade only.
`_fit_ar1_fallback` has two call sites, both inside `fit_var`. No new files.

## PART 4 — Verification
```bash
.venv/bin/python -m pytest tests/test_var_fallback.py -q
.venv/bin/python -m pytest tests/test_phase6_forecasting.py -q
ruff check . && ruff format --check .
```
Acceptance:
1. A forced VAR failure returns metrics with `model_name="ar1_fallback"`, a non-empty
   `error` containing the VAR's reason, and forecasts that are not None.
2. A clean VAR returns `var(lag=N)` with `error=None` (non-regression).
3. The refit cap uses the full-data length, demonstrated on data where the training cap is
   smaller.
4. No production code references the literal `"ar1"` as a model name.

## PART 5 — Not doing
- Not replacing the fallback (measured 1.02× worse — a fine engineering choice).
- Not removing the lag from `var(lag=N)` (mechanism real, effect unproven; recorded instead).
- Not changing `dropna()` (would move published numbers).