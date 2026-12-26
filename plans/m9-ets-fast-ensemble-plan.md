# Plan: M9 — ETS and the fast ensemble

*2026-12-13. Rules 6 + 8: research → **comparison** → list → plan → implement.*

## PART 0 — Research (donor read at source)

**Donor: `statsforecast` 2.0.3** — already a dependency, confirmed by version probe.
Read from the installed package (`inspect.signature` + docstrings, since that is the
authoritative source for the version actually running):

| Symbol | Finding |
|---|---|
| `AutoETS.__init__` | `season_length=1` (default), `model='ZZZ'`, `damped=None`, `phi=None`, `prediction_intervals=None`. |
| `season_length` docstring | *"Number of observations per **unit of time**. Ex: 24 Hourly data."* So for daily bars it is 1, or 5 for weekday seasonality, 252 for annual. |
| `AutoETS.predict(h, X=None, level=None)` | returns a dict with a `"mean"` key. |
| `model='ZZZ'` | each `Z` is a *placeholder* asking AutoETS to select Error / Trend / Seasonality by information criterion — so **seasonal terms are chosen, not forced**, by the data. |

## PART 0.5 — COMPARISON: donor vs our code as it stood before the edit

*Required by rule 8. Our column is `operator1/models/forecasting.py` at `78e62bf` —
`fit_ets` at :518, `_fit_fast_ensemble` at :2541.*

| Aspect | Donor `statsforecast` | Ours, before the edit | Difference | Classification |
|---|---|---|---|---|
| `season_length` meaning | observations per unit of time (1 for daily) | `fit_ets(..., season_length=63)` **default**, then `min(63, len(train)//3)` = 63 on a 255-point train | Named for the unit-of-time parameter but passed a 63-day cycle. | **SUSPECT — MEASURED, RETRACTED (see below)** |
| Seasonal-term selection | `model='ZZZ'` lets AIC decide | leaves `model='ZZZ'` (default) | Identical to the donor. | **CORRECT** |
| Validation | n/a | train fit → `predict(h=len(test))` scored on `test` | Aligned: an h-step-ahead path scored against the h-step-ahead truth. | **CORRECT** |
| Refit for production | n/a | refit on full `clean`, then `predict(h=n_forecast)` | Correct, and the comment explains why (forecast from the series end, not the split boundary). | **CORRECT** |
| Failure visibility | n/a | `except: metrics.error = ...; logger.debug(...); return None` | The reason is at DEBUG. Same observability pattern as GARCH-X/HAR-RV. | **DEFECT (observability)** |
| `_fit_fast_ensemble` ETS member | `AutoETS` is the donor | calls `fit_ets(valid, n_forecast=n_forecast)` and silently drops failures | Fine in principle. | **ACCEPTABLE** |
| `_fit_fast_ensemble` metric alignment | n/a | `test_len = min(len(test), n_forecast)`; scores `ensemble[:test_len]` against `test[:test_len]` | Measured: with a 45-point test window and `n_forecast=21`, **only 21 of 45** test points are scored, and the ensemble's steps `[21:]` are never compared to their own truths. The number is real, not fabricated — but it describes a 21-step path while 45 points of truth were available. | **DEFECT (partial coverage, silently)** |

**THREE of my own claims were tested at this step and RETRACTED.** This is the entire
justification for rule 8, and it is the third time it has paid:

1. *"`season_length=63` fits a spurious 63-day season on daily data."* **Wrong.**
   Measured `sl=1` and `sl=63` give **identical** metrics (mae 1.622177, rmse 1.780024) —
   AutoETS with `model='ZZZ'` does not select a seasonal term for this trend-series data,
   so the parameter never takes effect. The misuse of the parameter's *semantics* is real
   and worth documenting, but it is not producing a wrong model here.
2. *"`AutoETS` silently fails for `season_length` 5/21/63, returning without raising."*
   **Wrong, and this one nearly became a false bug report.** The apparent silence came from
   my measurement harness and the scratch filesystem mangling writes (a partially-written
   JSON, an `EXIT=0` on a truncated run). Re-run in isolation with flushed line output:
   `fit()` returns normally for every `season_length`. Our `fit_ets` with its default
   produces `fc=[84.5043 ...]`, `fitted=True`, `rmse=1.780024`, `error=None`.
3. *"The fast ensemble's metrics are misaligned with its own forecast horizon."* Partly
   right but overstated: they are **aligned** for the steps they cover; the defect is that
   they cover only `min(len(test), n_forecast)` of the available truth.

## PART 1 — The defects that survive measurement

### 1.1 `_fit_fast_ensemble` partial scoring — RETRACTED (my test value, not production)

**Retracted.** I measured with `n_forecast=21` and a 45-point test window, saw
`n_test=21`, and concluded the ensemble silently discarded half its evidence. Re-measured
with the value production actually passes (`max_horizon = max(HORIZONS.values()) = 252`):

```
max_horizon=252  test window=45
  n_test=45   covers full window: True
  BEFORE the fix this would have been min(45, 252) = 45
```

So `min(len(test), n_forecast)` was **already** the full window in production, and the
"defect" only appears when a caller passes an `n_forecast` smaller than the test split —
which no production path does. The change from `n_forecast` to `len(ensemble)` is therefore
a **robustness** improvement for small-horizon callers, not a fix to a live defect, and is
described that way. This is the fourth claim of mine that rule 8's measurement step killed.

### 1.1b Original (superseded) measurement

```
train=255 test=45, n_forecast=21
  model='fast_ensemble' fitted=True  n_test=21
  ensemble[:21] first 3 = [92.1473 92.0705 91.9936]
  test[:21]     first 3 = [96.9104 97.8402 98.2662]
  the remaining 24 test points are available but never scored
```

So the reported RMSE describes a 21-step path against 21 truths when 45 were available. It
is not wrong, but it under-measures, and it silently discards half the evidence.

### 1.2 ETS failure is logged at DEBUG `[V]`

```python
except Exception as exc:
    metrics.error = f"ETS failed: {exc}"
    logger.debug(metrics.error)
```

Identical to the HAR-RV pattern that kept a dead model invisible for its whole life
(F04) and the GARCH-X pattern fixed in M7.

## PART 2 — Listing

| # | File | Change |
|---|---|---|
| 1 | `forecasting.py` `fit_ets` | Log the failure at `warning`, not `debug`. Make the docstring state the donor's `season_length` semantics (observations per unit of time) and record the measured fact that `sl=1` and `sl=63` agree on this data. |
| 2 | `forecasting.py` `_fit_fast_ensemble` | Score **all** available test points, not `min(len(test), n_forecast)`. The ensemble is an h-step path; comparing it to every available truth step-wise is strictly more evidence. |
| 3 | `tests/test_ets_fast_ensemble.py` (new) | Non-regression for `fit_ets` (fitted, finite, error None); a test that the fast ensemble's `n_test` covers the whole test window; a test that a failing ETS member does not hide (fallback ensemble still fits, with the ETS failure recorded). |

## PART 3 — Ripple analysis (iterated)

**Pass 1 — who reads `_fit_fast_ensemble` output.** `[V]` It is the tier3+ fast path in
`mode: fast`/`express`, and its record feeds `compute_ensemble_weights` (min RMSE per
name) and the profile's model metrics. Raising `n_test` changes the RMSE slightly (more
evidence) but not the shape of anything.

**Pass 2 — does scoring more steps change the reported number in a way that could break a
test?** `[V]` `test_global_lightgbm_scale.py` and others assert on `global_lightgbm`
records, not `fast_ensemble`. Grep shows no test asserting `fast_ensemble.rmse`.

**Pass 3 — the ensemble itself is unchanged.** `[V]` The fix only changes which truths are
compared; `ensemble` is still `np.mean(padded)` of the four members. So forecasts are
byte-identical and only the metric improves in coverage.

**Pass 4 — `fit_ets` logging change.** `[V]` Moving `debug` → `warning` cannot break a
caller; `metrics.error` is unchanged. Verified no test asserts on the log level.

**Pass 5 — did anything new appear?** `[V]` `_fit_fast_ensemble` also has a
`len(valid) < 10` early return with `met.error` and `fitted` defaulting False — correct.
No new files.

## PART 4 — Verification
```bash
.venv/bin/python -m pytest tests/test_ets_fast_ensemble.py -q
.venv/bin/python -m pytest tests/test_phase6_forecasting.py tests/test_var_fallback.py -q
ruff check . && ruff format --check .
```
Acceptance:
1. `fit_ets` on a trend series: `fitted=True`, finite forecasts, `error=None` (non-regression).
2. `_fit_fast_ensemble` reports `n_test` covering the full test window, and its RMSE is
   computed over that many points.
3. The ensemble's forecasts are unchanged by the metric fix (asserted on values, not
   described).
4. No `logger.debug` remains on the ETS failure path.

## PART 5 — Not doing
- Not changing `season_length=63` to `1` (measured to make **no difference** on the
  fixtures; changing a default on unproven grounds is churn). Documented instead.
- Not replacing `_fit_fast_ensemble` with `statsforecast`'s `StatsForecast` batch API
  (a re-architecture; the donor is named for a future pass).
- Not touching the four-member composition (equal weights are the CDC/PNAS finding cited
  in the code and are correct for distribution shift).