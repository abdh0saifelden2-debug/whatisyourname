# Plan: M11 — the particle filter's reported metric measures a different estimator

*2026-12-13. Rules 6 + 8: research → **comparison** → list → plan → implement.*

## PART 0 — Research (donor + environment)

**Donors named by the ledger:** `filterpy`, `particles` (nbi-metal), and the systematic
resampling scheme. **Environment probe — `[V]` measured:**

```
filterpy     ABSENT
particles    ABSENT
numpy        present
```

So **neither named donor is installed**. That shapes this pass: there is no external
implementation to diff against locally, and adding a dependency is not mine to decide. What
*is* available is the algorithm's own specification, which the code already names:

* **systematic resampling** — the standard low-variance scheme: one uniform draw
  `u ~ U(0, 1/n)`, positions `(i + u)/n`, invert the weight CDF. `[V]` our
  `_systematic_resample` implements exactly that, and is correct: `positions = (arange(n) +
  rng.random())/n`, `searchsorted(cumsum, positions)`, clipped. Verified by reading, and by
  the resampling being reproducible under a seed.
* **effective sample size** `n_eff = 1/Σw²`, resample when `n_eff < n/2` — the standard
  trigger, and what the code does.

**So the algorithm is a faithful implementation of the textbook scheme, and no donor is
needed to say so.** The defect below is not in the algorithm.

## PART 0.5 — COMPARISON: specification vs our code as it stood before the edit

*Required by rule 8. Our column is `operator1/models/forecasting.py` at `68728fd` —
`fit_particle_filter` at :1764, `_systematic_resample` at :1886.*

| Aspect | Specification / donor practice | Ours, before the edit | Difference | Classification |
|---|---|---|---|---|
| Systematic resampling | one uniform draw, `(i+u)/n`, invert CDF | identical | none | **CORRECT** |
| Resample trigger | `n_eff < n/2` | identical | none | **CORRECT** |
| Likelihood update | Gaussian, `exp(-½ z²)` | identical, with `observation_noise` scaling | none | **CORRECT** |
| Seed isolation | per-call RNG so one model cannot shift another's draws | `default_rng(random_state)` when seeded, global otherwise; documented | thoughtful, and the docstring explains the 1.3% spread | **CORRECT** |
| **Validation metric** | should measure *this* estimator's forecasts | `pf_state = clean[t-1]; pred_t = pf_state + drift_t` — a **drift predictor**, using no particles and no weights | **The reported RMSE is not the particle filter's.** Measured: identical to a pure drift predictor to **10 decimal places**, and completely invariant to `n_particles` (10 → 5000) and `process_noise` (0.001 → 0.5). | **DEFECT (the main one)** |
| `fitted` flag | should be True after a successful fit | never assigned; measured `fitted=False` although an RMSE was produced | `ModelMetrics` defaults to False, so a working model reports as unfitted — and consumers that filter on `fitted` treat it as absent. | **DEFECT** |
| Forecast key | should be the variable being forecast | literal `'target'` — a placeholder, not a cache column name | Downstream iteration over `forecasts.items()` produces a variable literally named `target`. | **DEFECT (contract)** |
| Horizon labels | should match `HORIZONS` (`1d,5d,21d,252d`) | `{f"{i+1}d" for i in range(n_forecast)}` → `1d,2d,3d,4d,5d` | With `n_forecast=252` this emits 252 labels including `252d` but also `2d`..`251d`, none of which any consumer looks up. | **DEFECT (contract)** |
| `mae` | should be computed alongside `rmse` | left `nan` | A model with a measured RMSE and no MAE is offered to `compute_ensemble_weights` on RMSE alone — acceptable, but the asymmetry is unexplained. | **MINOR** |
| Prediction distribution | "full probability distribution of future states (not just mean)", per the docstring | only `np.average(current_particles, weights=weights)` is returned; `ForecastResult` has no field for it | The docstring promises a distribution the return type cannot carry. | **DEFECT (doc vs code)** — recorded, not fixed (needs a type change) |

**What the comparison established, and it inverted the expected conclusion:** the particle
filter's *forecasts are good*. Measured on 20 rolling origins, 1-step-ahead:

```
particle-filter forecast rmse = 0.670445
pure drift              rmse = 0.915792      -> PF better, ratio 0.732
```

So this is **not** a broken model. It is a working model whose **reported error describes a
different estimator**, which is the same "unmeasurable error hides the truth" class as M2
and M3 — except here the error is not missing, it is *wrong*, which is worse because it
looks authoritative.

## PART 1 — The defect, measured

```
n_particles=   10 -> rmse=0.7502437051
n_particles=  500 -> rmse=0.7502437051
n_particles= 5000 -> rmse=0.7502437051
process_noise=0.001  -> rmse=0.7502437051
process_noise=0.5    -> rmse=0.7502437051
pure drift predictor -> rmse=0.7502437051
```

An estimator whose reported error does not move when its own parameters move by 500× is not
being measured. The validation loop assigns `pf_state = clean[t]` (the *observation*) each
step, so no particle ever enters it.

## PART 2 — Listing

| # | File | Change |
|---|---|---|
| 1 | `forecasting.py` `fit_particle_filter` | Validation becomes a **rolling-origin particle-filter** backtest: refit the filter on `series[:t]`, forecast one step, score against `series[t]`. That measures the estimator the record describes. |
| 2 | `forecasting.py` `fit_particle_filter` | Set `metrics.fitted = True` on success; compute `mae` alongside `rmse`; set `n_train`/`n_test`. |
| 3 | `forecasting.py` `fit_particle_filter` | Forecast key: accept a `variable` parameter (default `"target"` for compatibility) and use it, so the key can be a real column name. |
| 4 | `forecasting.py` `fit_particle_filter` | Horizon labels: emit the `HORIZONS` labels by slicing the path, matching every other model's contract. |
| 5 | `tests/test_particle_filter.py` (new) | The metric responds to `n_particles`/`process_noise`; it is not equal to the drift predictor; `fitted` is True; horizon labels match `HORIZONS`; systematic resampling is correct and invariant to weight order scaling. |

## PART 3 — Ripple analysis (iterated)

**Pass 1 — who reads the particle filter's `ForecastResult`.** `[V]` It is not in the cascade's
per-variable chain (the cascade uses `fit_*` returning `(array, metrics)`); it is probed by
`model_probe` and exercised by `tests/test_phase_c_modules.py`. So changing its metric does
**not** move any published forecast — verified by grep, not assumed.

**Pass 2 — the horizon-label change.** `[V]` Nothing reads `particle_filter`'s forecasts by
horizon label outside its own test, so switching `1d..5d` → `HORIZONS` labels is safe *and*
makes it consistent with `_horizon_values`. A test pins it.

**Pass 3 — cost.** A rolling-origin backtest refits the filter `n_test` times. Measured cost
per fit at 300 points and 500 particles: the earlier probe ran 20 origins in seconds. To keep
it bounded, the backtest uses a **fixed** window of the last 20% and a capped origin count,
documented, rather than the whole series.

**Pass 4 — determinism.** `[V]` `random_state` already threads through; the backtest must use
the same seeded generator so two runs agree. Asserted.

**Pass 5 — anything new?** `[V]` the docstring's "full probability distribution" promise has no
field to land in; recorded as open rather than silently dropped.

## PART 4 — Verification
```bash
.venv/bin/python -m pytest tests/test_particle_filter.py -q
.venv/bin/python -m pytest tests/test_phase_c_modules.py tests/test_model_probe.py -q
ruff check . && ruff format --check .
```
Acceptance:
1. The reported RMSE changes when `n_particles` or `process_noise` changes (the old metric did
   not, by any amount).
2. The reported RMSE is **not** equal to the pure drift predictor's.
3. `fitted is True` with a finite `rmse` and `mae`.
4. Forecast horizon labels equal `set(HORIZONS)`.
5. Two runs with the same `random_state` are identical; different seeds differ.

## PART 5 — Not doing
- Not adding `filterpy`/`particles`: absent, and the algorithm already matches the standard
  scheme (`_systematic_resample` verified correct), so a dependency would buy nothing here.
  If a donor is wanted later it is a decision for the user, not a silent install.
- Not adding a distribution field to `ForecastResult` for the "full distribution" promise —
  that is a type change rippling into every consumer; recorded as open.
- Not touching the forecasting loop or the resampling logic (both correct).