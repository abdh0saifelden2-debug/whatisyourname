# Plan: M3 / O3 / O5 — HAR-RV publishes the wrong quantity and cannot be measured

*2026-12-13. Per the user's standing rule: research → list → plan → implement.
Research is done and cited below; this document is the list + plan.*

## PART 0 — Research (donor read at source)

**Donor: `bashtage/arch` 8.0.0** — already our dependency, the HARX we call.

| Read | Finding |
|---|---|
| `arch/univariate/mean.py:478` `class HARX(ARCHModel)` | HARX is an **ARCHModel (mean model)**, not a volatility process. `lags=[1,5,22]` is the Corsi daily/weekly/monthly structure. `hold_back` exists to align samples across lag lengths. |
| `arch/univariate/mean.py:517-523` (`rescale`) | *"Flag indicating whether to automatically rescale data if the scale of the data is likely to produce convergence issues… If True, then y is rescaled and the new scale is reported in the estimation results."* So an auto-rescale **silently changes units** unless `results.scale` is honoured. |
| `arch/univariate/base.py:2913` `ARCHModelForecast` | `mean` = *"Forecasts of the conditional mean"*; `variance` = *"Forecasts of the conditional variance"*; `residual_variance` = *"conditional variance of the residuals"*. |

**Measured (arch 8.0.0, 500-point GARCH-like series), because the docstring wording
is generic to ARCHModel and is a trap in this context:**

```
params: Const 1.3891  lag1 0.0664  lag5 0.0050  lag22 -0.0587  sigma2 4.3772
scale:  1.0
forecast(horizon=3), last origin:
  mean     [1.335838 1.411947 1.416566]   <- varies with horizon, tracks y.mean()=1.3924
  variance [4.377198 4.395541 4.395569]   <- ~= sigma2, the residual error variance
  residvar [4.377198 4.377198 4.377198]   <- constant
naive trailing-22 mean of y: 1.173302
```

**Conclusion.** For HARX fitted to a *variance* target:
- `.mean` **is** the HAR forecast of realized variance (the quantity the model
  exists to produce);
- `.variance` is the forecast variance of `y` *around its conditional mean* — a
  second-order quantity that coincides with `sigma2` here and is **constant**,
  which is exactly what the published series measured (sd 0.000129 over 60 origins).

So the repo's current `.variance` read is wrong, and my earlier
measurement-only diagnosis is confirmed *by the donor's own source*, not just by
output shape. Google's `tf-quant-finance` has no HAR model, so arch is the correct
and only donor here (Qlib has none either — recorded in `model-quality-ledger.md`
M3 row listing `arch` `HARX`).

## PART 1 — Listing: every file and every change

| # | File | Change |
|---|---|---|
| 1 | `operator1/models/forecasting.py` | Read `forecast().mean`, not `.variance`. Honour `res.scale` if arch auto-rescaled. Named `_HAR_SCALE` constant instead of a bare `10000`. |
| 2 | `operator1/models/forecasting.py` | Compute a **real** rolling-origin 1-step holdout RMSE/MAE + residuals, so the record is weightable and enters the conformal pool. Stays NaN only when it genuinely cannot be measured. |
| 3 | `operator1/models/forecasting.py` | `_HAR_SYNTHETIC_VAR` reserved name (O5): stop writing `result.forecasts["volatility_har"]` / `model_used[...]`, which collided with real variables. Publish via `ForecastResult.har_vol_forecast` / `.har_vol_metrics`. |
| 4 | `operator1/models/forecasting.py` | `ForecastResult.har_vol_forecast`, `.har_vol_metrics` fields. |
| 5 | `tests/test_model_forecast_values.py` | **Invert** `test_har_rv_actually_runs_and_registers`: it currently asserts `np.isnan(rec.rmse)` ("rmse must stay NaN") and that `"volatility_har" in result.forecasts`. Both encode the defect. |
| 6 | `tests/test_har_rv_correctness.py` (new) | The quality tests: `.mean` vs `.variance` identity check, RMSE finite and better than a constant, namespace collision gone, scale honoured. |
| 7 | `RESEARCH_STATE.md` / `plans/model-quality-ledger.md` | M3 FAIL→FIXED with the measured table. |

## PART 2 — Ripple analysis (iterated)

**Pass 1 — who reads the changed fields.** `[V]` `compute_ensemble_weights`
(`prediction_aggregator.py:415`) keys by `model_name`, takes min finite RMSE, skips
`rmse < MIN_RMSE_FOR_WEIGHTING`. `compute_bma_between_model_std` (`:465`) requires
`m.variable == variable` **and** finite rmse.

**Pass 2 — consequence, and it changes the design.** Giving HAR a finite RMSE makes
`har_rv` participate in `compute_ensemble_weights` for **every** variable, because
that function does not filter on `variable`. A weekly-sigma RMSE would then become
`har_rv`'s weight everywhere. `[V]` This is why the record must carry a **reserved
variable name** and why `har_vol_*` are separate fields: BMA is variable-scoped so it
cannot cross, and the weight function's cross-variable blindness is contained by the
name being reserved rather than resembling a cache column.

**Pass 3 — conformal pool.** `[V]` `forecasting.py:4159` ingests
`met.test_residuals` when `fitted and test_residuals`, else `±rmse` when finite.
Measured pool today: 2 real-residual + 2 synthetic records; `volatility_har`
contributes nothing. After the fix it contributes 60 real residuals in
**volatility units**, mixing with price residuals. `[D]` Keep them: that mixture
already exists (`garch` contributes `±0.0073`), and excluding HAR would be a
different, unrequested change. Recorded as a known limitation, not silently
"fixed".

**Pass 4 — tests that pin the old behaviour.** `[V]` `test_model_forecast_values.py:128`
asserts `np.isnan(rec.rmse)` and `"volatility_har" in result.forecasts`. Inverted
deliberately with the reason in the docstring; not deleted.

**Pass 5 — the generic consumer that disproved my earlier "dead code" claim.**
`[V]` `multi_frequency_runner.py:315` iterates `forecast_result.forecasts.items()`
into `forecast_summary`. Removing the `volatility_har` key **drops** it from the
per-frequency summary. `[D]` Accept, and make it explicit: the HAR output moves to
`har_vol_forecast`, so the summary loses a volatility pseudo-variable that was never
a cache column. Anything wanting it reads the new field.

**Pass 6 — did anything new appear?** One: `n_real_obs` gating
(`plans/n-real-obs-gating-plan.md`) would apply to any newly published metric. HAR's
RMSE is over realized-variance proxies, not filings, so support gating is not
applicable. No further files.

## PART 3 — Verification
```bash
.venv/bin/python -c "import operator1.models.forecasting"
.venv/bin/python -m pytest tests/test_har_rv_correctness.py tests/test_model_forecast_values.py -q
ruff check . && ruff format --check .
# full suite: CI only
```
Acceptance:
1. `har_vol_forecast` varies with horizon and tracks the trailing realized variance,
   not a constant (`sd > 1e-3` across origins).
2. rmse is finite and beats a constant/naive predictor on a clustered series.
3. `volatility_har` no longer appears in `forecasts` or `model_used`; passing it as a
   variable leaves its own forecast intact.
4. `res.scale != 1.0` is inverted, so units are right if arch rescales.
5. No BMA cross-contamination: `compute_bma_between_model_std(metrics, {}, "close", "1d")`
   unchanged by HAR's new rmse.

## PART 4 — Not doing
- Not changing the `_rv = returns**2` proxy (standard Andersen–Bollerslev when
  intraday data is absent; documented in place).
- Not changing the conformal pool composition (Pass 3).
- Not re-enabling the `volatility_har` pseudo-variable anywhere.