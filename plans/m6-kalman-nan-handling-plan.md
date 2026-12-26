# Plan: M6 — Kalman discards the timeline instead of modelling missing observations

*2026-12-13. Rule 6: research → list → plan → implement.*

## PART 0 — Research (donor read at source)

**Donor: `statsmodels` `tsa/statespace/structural.py` `UnobservedComponents`** — already
a dependency (`pykalman` is **absent** from the environment, measured, so the ledger's
"`pykalman`, `statsmodels`" pair resolves to statsmodels alone).

| Read | Finding |
|---|---|
| `UnobservedComponents.__init__` params | `level="local level"` is the documented string spec for a level/trend component — our usage is correct. |
| `level` docstring | *"Whether or not to include a level component... Can also be a string specification."* |
| **NaN support, executed** | `UnobservedComponents(y, level="local level")` with 43 of 300 values NaN → **`nobs = 300`**, i.e. statsmodels keeps the full timeline and treats NaN as a missing observation. This is the standard state-space contract. |
| Fit convergence, executed | `converged=True, iterations=13, warnflag=0` at our `maxiter=200`. Parameters `sigma2.irregular=0.0`, `sigma2.level=0.2177`. No convergence defect. |

## PART 0.5 — COMPARISON: donor vs our code as it stood before the edit

*Required by rule 8 ("comparison before listing"): the side-by-side must be written
before the listing and planning sections, so the plan targets the real difference rather
than an assumed one. Our column is the code at `17ed42d:operator1/models/forecasting.py`,
retrieved from git, not from memory.*

| Aspect | Donor: `statsmodels` `UnobservedComponents` | Ours, immediately before the edit | Difference | Classification |
|---|---|---|---|---|
| **NaN / missing observations** | Accepts the array as-is; `nobs == 300` on an array holding 43 NaN. Missing values are a first-class state-space concept, handled by the Kalman recursion itself. | `clean = series[~np.isnan(series)]` then fits `clean` (lines 30, 37, 59 of the pre-edit function). | Ours **removes** the capability the docstring advertises. Gaps become steps that never happened: measured `n_train=218` from 257 observations. | **DEFECT** |
| **Docstring vs behaviour** | n/a | Docstring: *"may contain NaN -- the Kalman filter handles missing observations natively."* Behaviour: NaN is stripped before the fit. | The documented contract is unreachable. | **DEFECT** (same root cause) |
| **Train/test split boundary** | n/a | `_split_train_test(clean)` — positional split of the **compacted** index. | Validation windows stop corresponding to real dates. | **DEFECT** (consequence) |
| **Minimum-observation gate** | n/a | `len(clean) < _MIN_OBS_KALMAN` — counts non-NaN values. | The *criterion* (observed count) is correct; it was applied to the wrong array only because the array had already been compacted. | **DELIBERATE — keep the criterion** |
| **Model specification** | `level="local level"` is the documented string spec for a level component | `UnobservedComponents(..., level="local level")` | Identical. | **CORRECT** |
| **Estimation settings** | `fit(disp=False, maxiter=...)` supported | `maxiter=200`, `disp=False` | Measured `converged=True`, 13 iterations — 200 is ample. | **CORRECT — do not raise** |
| **Refit-then-forecast pattern** | `get_forecast(steps=h).predicted_mean` | Validation fit on `train`, then a full refit on all data, then `get_forecast(steps=n_forecast)` | Identical pattern, and the right one: validate on held-out data, forecast from a model fitted on everything. | **CORRECT** |
| **Validation metric masking** | n/a | `_compute_metrics` and `_compute_residuals` both mask NaN pairs | Already correct, so the fix does not need to add masking — this is why the change is small. | **CORRECT — verified before relying on it** |
| **Forecast shape across horizons** | A local level has no drift term, so every h-step forecast equals the current level | Returns a constant array | Constant **by construction**. Measured 0.000145 from the last actual. | **CORRECT — not a defect** (see below) |
| **Alternative donor** | `pykalman` | not used | `pykalman` is **absent** from the environment (measured). statsmodels is present, is the documented donor in the ledger, and its NaN support is precisely the feature we want. | **OUT OF SCOPE — do not add a dependency** |

**What the comparison changed about the plan.** Two of my own hypotheses died at this
step rather than becoming code changes, which is exactly what the rule is for:

1. *"The flat h-step forecast means it is not forecasting."* Wrong. The donor's local
   level has no drift, so a constant path is the model's specification. Measured gap from
   the last actual: **0.000145**. Had this gone into the listing, I would have
   "fixed" a correct model.
2. *"The fit is not converging, so raise `maxiter`."* Wrong. `converged=True`, 13
   iterations, `warnflag=0`.

So the comparison left exactly **one** defect (NaN handling) with three consequences
(the compaction, the unreachable docstring, the shifted split boundary) and seven
aspects confirmed correct or deliberately kept. The listing below follows from that.

## PART 1 — Measured state of `fit_kalman`

### 1.1 Model quality: CORRECT `[V]`

Rolling-origin, 40 origins, 1-step-ahead, versus the naive last-value forecast:

| series | Kalman RMSE | naive RMSE | verdict |
|---|---|---|---|
| pure random walk | 0.49616 | 0.49600 | tie (naive is optimal on a random walk — a correct result) |
| random walk + noise | 2.21736 | 2.72056 | **Kalman wins** (the local level extracts signal from noise) |
| mean-reverting | 1.10682 | 1.12499 | **Kalman wins** |

So M6's modelling is not broken. Two hypotheses of mine were tested and **retracted**:

* "the h-step forecast is flat, so it is not forecasting" — **wrong**. A local-level
  model's h-step forecast *is* the current level, constant by construction. Measured:
  `fc[0] = 95.220263` against last actual `95.220408`, a difference of **0.000145**.
  Flat is correct here.
* "the fit does not converge" — **wrong**. `converged=True`, 13 iterations.

### 1.2 NaN handling: WRONG (measured) `[V]`

The docstring says:

> `series: 1-D array of observed values (may contain NaN -- the Kalman filter handles missing observations natively.)`

The code does not let it:

```python
clean = series[~np.isnan(series)]  # compacts the series
if len(clean) < _MIN_OBS_KALMAN:
    ...
train, test = _split_train_test(clean)  # splits the COMPACTED index
```

Measured consequence: with 1-in-7 values NaN over 300 points,

```
fitted=True  n_train=218   (non-NaN = 257, so 257 -> 218 after the 85% split)
```

The series was **compacted to 257 observations before fitting**, so:
1. the documented capability is unreachable — `UnobservedComponents` accepts the NaN
   array directly and reports `nobs=300`;
2. every gap is treated as if that step never happened, so the model is fitted against a
   timeline that does not exist — gaps in a financial series are weekends, filing lags
   and suspensions, and collapsing them shifts the inferred level velocity;
3. `train`/`test` boundaries are computed on the compacted index, so validation windows
   do not correspond to the actual dates.

**[V] This is reachable in production**, not theoretical: `_extract_series` documents
that it returns *"whatever the estimator produced -- observed, estimated, or still NaN"*,
so NaN can reach `fit_kalman`.

**[D] This is the only defect. Fix it, verify the model is otherwise untouched.**

## PART 2 — Listing

| # | File | Change |
|---|---|---|
| 1 | `operator1/models/forecasting.py` `fit_kalman` | Pass the full series (with NaN) to `UnobservedComponents`; gate on the count of **non-NaN** observations; split on the **timeline** so validation windows are real dates. |
| 2 | `tests/test_kalman_nan.py` (new) | The docstring's promise, asserted: NaN accepted, `nobs` preserves the timeline, identical output when there are no NaN, and the metric gating still uses an observation count. |

## PART 3 — Ripple analysis (iterated)

**Pass 1 — callers.** `[V]` `fit_kalman` is called from `fit_kalman_per_regime`
(fallback), from the cascade for tier1/tier2 (`forecasting.py` ~3050), and from
`_burnout_refit`. All pass a numpy array; all benefit identically.

**Pass 2 — does passing NaN change the no-NaN path?** `[V]` No: when there are no NaN
values, `series[~isnan]` is the same array, so the old and new code pass identical data
to statsmodels. This must be asserted byte-exact.

**Pass 3 — `_split_train_test` on a NaN-bearing array.** `[V]` It slices by position
(`series[:split]`), which is exactly what we now want — a *date* boundary. Measured
before the fix: it was slicing the compacted array, so `n_train` was 218 rather than
255. The helper needs no change; its caller was wrong.

**Pass 4 — metric correctness with NaN test data.** `[V]` `_compute_metrics` masks NaN
pairs (`~(isnan(y_true) | isnan(y_pred))`), so validation over a test window containing
NaN yields metrics over the observed entries rather than NaN. `_compute_residuals` is
called alongside; must confirm it does the same.

**Pass 5 — the `_MIN_OBS_KALMAN` gate.** Today it counts `len(clean)` — non-NaN values —
which is the right *criterion* applied to the wrong array. After the change the criterion
is unchanged in meaning: require ≥30 **observations**, while passing the full timeline.
So the gate behaviour is preserved deliberately, not incidentally.

**Pass 6 — did anything new appear?** `fit_kalman_per_regime` calls `fit_kalman` with
`np.asarray(series_thin)`-style slices; if it pre-filters NaN the fix is neutral there.
`[V]` No other NaN-compacting site in the Kalman family. No new files.

## PART 4 — Verification
```bash
.venv/bin/python -m pytest tests/test_kalman_nan.py tests/test_phase6_forecasting.py -q
ruff check . && ruff format --check .
```
Acceptance (each executed, not argued):
1. A NaN-bearing series fits, and the model's `nobs` equals the **full length**.
2. With no NaN present, forecasts and metrics are **identical** to the pre-fix values
   (the non-destruction guarantee).
3. The `_MIN_OBS_KALMAN` gate still triggers on a **non-NaN count** below 30.
4. Validation metrics over a NaN-containing test window are computed over observed
   entries, not NaN.

## PART 5 — Not doing
- Not replacing statsmodels with `pykalman` (absent, and statsmodels' NaN support is the
  feature we want).
- Not changing the local-level specification (`level="local level"` is the donor's
  documented string and measured adequate).
- Not raising `maxiter` (convergence measured at 13 iterations).
- Not "fixing" the flat h-step forecast — it is correct, and the measurement is recorded
  so it is not re-raised.