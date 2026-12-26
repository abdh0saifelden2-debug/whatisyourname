# Model quality ledger: every computation model, with the expert implementation to steal from

*2026-12-12. The user's framing: "the current computation models are AI slop …
find how to correctly implement them in Microsoft's Qlib or Google's Quant lib or
other similar projects that uses them since they are made by experts and
integrating from them is the highest of quality."*

`**[V]**` = verified this session by reading our code or theirs. `**[D]**` = decision
with a reason. Priority is **not** by how bad our code looks — it is by
*measurable evidence that ours is wrong*, which is what the entries marked
`WRONG` have and the rest do not.

---

## Already borrowed from an expert source, and verified so far

| Model | Donor | Status |
|---|---|---|
| **Monte Carlo** | `google/tf-quant-finance` + QuantLib framing | **Review done** — see `plans/monte-carlo-adoption-review.md`. Two of three borrowings real; the **draws seam is unconnected** (one end exists, no production caller). Phases 4/5/6 verified in code |
| **Cache handler** | Qlib `Handler`/`Processor` shape | **Verified** — `DATA_KEYS`, `Processor`, `CacheHandler`, `build_daily`, `assert_contract` all present and used |
| **Registry** | Qlib `Registry` | **Verified** — `registry.py`, callable-based by deliberate difference |
| **Provenance / restricted pickle** | Qlib `Recorder`/`serial` | **Verified** — `monitoring/provenance.py`, `safe_pickle.py` |
| **Segments / window generation** | Qlib `RollingGen` | **Verified** — `segment_plan.py` + wired to `--walk-forward` this session |
| **Monte Carlo** (James-Stein, antithetic, log-sum-exp) | QuantLib + tf-quant | **Verified** — phases 1-6 in code |
| **Hierarchical reconciliation** | Nixtla `hierarchicalforecast` MinTrace | **Verified present and wired** — `hierarchical_reconciliation.py` (310 lines) called from `stage7_integration.py:589` |

---

## The list — priority by evidence of being wrong

### P0 — measured wrong (fix first)

| # | Model | Ours | Problem, measured | Expert source |
|---|---|---|---|---|
| **M1** | **Ensemble / BMA** | `compute_bma_between_model_std`, `aggregate_forecasts` | `0.0` regardless of forecast; weights never applied. **F02 + F03 in `RESEARCH_STATE.md`** | Qlib `model/ens/ensemble.py` + `ens/group.py` — group→reduce, `RollingEnsemble` dedup |
| **M2** | **`global_lightgbm`** | `_fit_global_lightgbm` | `close` 5d off by **2365×** (`-198413` vs actual 83.88); `fcf_yield` off by **554,890×**; accurate on large-magnitude `revenue` (0.988). `rmse=nan` hides it from every weighting path | Qlib `contrib/model/gbdt.py`; Nixtla `mlforecast` (per-series scaling, `GlobalForecastingModel`); M5 winners |
| **M3** | **HAR-RV** | HAR block in `forecasting.py` | **FIXED.** Was dead (ndarray `.dropna()`), then ran but published `forecast().variance` — which is `sigma2`, a CONSTANT — instead of `forecast().mean`, the conditional variance forecast. Measured: sd 0.000129 vs actual 0.007059, 2.1x too high, lost to the naive predictor. `rmse=nan` was the false premise that hid it. Now varies by horizon (0.0136→0.0120), real holdout RMSE 0.007659 which beats every causal baseline | `bashtage/arch` 8.0.0 `HARX`/`ARCHModelForecast` read at source; plan `plans/m3-har-rv-correctness-plan.md` |
| **M4** | **`distributional`** | `fit_distributional` | ~~Produces a conditional sigma under a level variable name~~ **CLAIM REFUTED — model is CORRECT (measured).** The returned array is the conditional **MEAN** at the target's own scale (measured 100.5635 vs expected condition mean 100.5523), and the sigma is carried separately in `ModelMetrics.conditional_sigma` (0.5365 vs a true residual std of 0.5144). Donor contract confirms the split: NGBoost `predict()` -> *point prediction*, `pred_dist()` -> *conditional distribution*. The consumer `prediction_aggregator:3633` uses `z*sigma*sqrt(h)`, which is correct because sigma is a **1-step** quantity. Both the code comment and this ledger row had it inverted; corrected in place. | `stanfordmlgroup/ngboost` `ngboost.py:788` `predict` / `:741` `pred_dist` — read at source |
| **M5** | **Draws seam** | `generate_normal_draws` / `generate_qmc_normal_draws` | Correct, **called by nothing**. No production run has ever used the seam | tf-quant `generate_mc_normal_draws` |

### P1 — the models most likely to be wrong, not yet measured

Each needs the same treatment: read ours, read theirs, list the differences, then
measure. Ranked by how much a defect would move published numbers.

| # | Model | Ours | Donor to compare against |
|---|---|---|---|
| **M6** | Kalman | `fit_kalman`, `fit_kalman_per_regime` | **DONE.** Model is CORRECT (measured: ties naive on a pure random walk 0.49616 vs 0.49600, where naive is optimal; beats it with observation noise 2.21736 vs 2.72056 and on a mean-reverting series 1.10682 vs 1.12499; `converged=True`, 13 iterations). ONE defect fixed: it compacted NaN out of the timeline (`clean = series[~isnan]`) while its docstring promised native missing-observation handling — measured `n_train=218` from 257 observations. `UnobservedComponents` accepts NaN directly (`nobs=300`), so the fix was to stop defeating the donor. The flat h-step forecast is CORRECT (local level has no drift; sat 0.000145 from the last actual) and is pinned by a test so it is not re-raised | `statsmodels` `UnobservedComponents` read at source + executed; `pykalman` is ABSENT from the environment; Qlib has no Kalman (recorded). Plan: `plans/m6-kalman-nan-handling-plan.md` |
| **M7** | GARCH / GARCH-MIDAS | `fit_garch`, `fit_garch_midas` | **DONE (partial).** `fit_garch` is CORRECT including its `.variance` read — measured implied vol 0.005448 vs last \|r\| 0.005895. That is the *opposite* of M3, where `.variance` was `sigma2` for HARX: the attribute is model-specific, and applying M3's fix mechanically would have broken a working model. **GARCH-MIDAS was 78x too small** — `sqrt((var/1e4)*(tau/1e4))` divides by 1e4 twice; measured 1.02e-04 vs true 7.9e-03, now 0.009947 (ratio 1.254). Also fixed: GARCH-X exog **misalignment** (69 of 98 rows paired a feature with the wrong return), the constant-predictor validation, and a deprecated `fillna(method=)`. ~~**M7c OPEN**~~ **DONE**: `ARX.forecast()` requires `x=` when the model has exogenous regressors, and the block never passed it, so `garch_x` had **never** been returned in production. Now supplies hold-last future exog; measured `model='garch_x'`, `error=None` for the first time. Policy decided by measurement: hold-last vs trailing-mean differ by **0.000%** in the variance forecast (the exog term enters the conditional MEAN; variance is GARCH-driven), so the no-assumption choice wins. Shape trap: arch takes 2-d `(nforecast,horizon)` only for a **single** exog variable, 3-d otherwise — my first fix broadcast `(1, n_features)` and was rejected, which M7's instrumentation reported in one step. Plan: `plans/m7c-garch-x-exog-forecast-plan.md` | `bashtage/arch` 8.0.0 `volatility.py:1463` `GARCH`, `:2271` `MIDASHyperbolic` (the real donor for the midas re-architecture, not yet adopted). Plan: `plans/m7-garch-plan.md` |
| **M8** | VAR | `fit_var`, `_fit_ar1_fallback` | **DONE.** VAR itself is correct (`forecast(...)[:, col_idx]`, AIC lag selection). The defect was the **fallback**: on any failure `fit_var` returned a univariate AR(1) with `model_name="ar1"`, `fitted=True` and **`error=None`** — the VAR's reason was written to a `parent_metrics` object the caller never receives. The cascade only sets `model_failed_var` when `fcast is None`, which a working fallback prevents, so a substituted model was reported as a successful VAR. Now `model_name="ar1_fallback"` with `error="var_failed_fallback_to_ar1: <reason>"`, and `_ar_models` (long-horizon dispatch) lists the new name. Refit cap corrected from `len(train)//3` to `len(clean)//3`. **Retracted at the comparison step:** I expected AR(1) to be materially worse — measured **1.02x** (0.617461 vs 0.607030), so the fallback is a fine choice and only its *reporting* was wrong. Also **unproven**: the `var(lag=N)` name could fragment ensemble weighting, but two fixtures each selected a single lag, so the effect is latent and recorded rather than fixed | `statsmodels` `tsa/vector_ar` + `ar_model.AutoReg`; Qlib sparse-LASSO VAR not adopted. Plan: `plans/m8-var-fallback-plan.md` |
| **M9** | ETS / Theta | `fit_ets`, `_fit_fast_ensemble` | **DONE (mostly refutation).** ETS is CORRECT. **Four of my claims died at the comparison step:** (1) "season_length=63 fits a spurious season" — measured `sl=1` and `sl=63` give IDENTICAL metrics (mae 1.622177, rmse 1.780024) because `model='ZZZ'` declines the seasonal term, so it is misdescribed not harmful; (2) "AutoETS silently fails for large season_length" — WRONG, the silence was my harness plus scratch-filesystem truncation; `fit()` returns normally for every value; (3) "fast-ensemble metrics misaligned" — overstated, they align for the steps they cover; (4) "discards half its evidence" — wrong in production, where `max_horizon=252` makes `min(45,252)=45` already the full window. **One real fix:** the ETS failure path logged at DEBUG (the F04 HAR-RV pattern) → now WARNING. Also bounds fast-ensemble scoring by the ensemble's own length, a robustness change for small-horizon callers | `statsforecast` 2.0.3 `AutoETS` read from the installed package. Plan: `plans/m9-ets-fast-ensemble-plan.md` |
| **M10** | LSTM / Transformer | `fit_lstm`, `fit_transformer`, `fit_batched_lstm` | **DONE (contract + fallbacks only).** **`torch` is ABSENT on the laptop** (measured) but **PRESENT in CI** — `requirements.txt:57` pins `torch==2.10.0`, which my first M10 note missed; a test asserting `TORCH_PRESENT is False` failed in CI and caught it. So the internals (weights, early stopping, gradient clipping) are verified **in CI** via `test_early_stopping_uses_holdout.py`, and locally only the fallback contract is exercised. Two real defects found and fixed: (1) the fallback **discarded its reason** — `fit_lstm` built `error="PyTorch not installed"` then returned a *different* metrics object with `error=None`, so a consumer saw `model_name='gradient_boosting', fitted=True, error=None`, indistinguishable from a real GBM fit; (2) `_ar_models` listed `"lstm_fallback_gbm"`/`"lstm_fallback_lr"`, names **nothing emits** (grep: each literal matched only that set entry), while the names the fallbacks actually emit were absent — so a fallback-won variable was silently excluded from long-horizon tree dispatch and plain `"lstm"` (an attempt that cannot succeed without torch) was included. F09's class again: a list that looks like a mechanism and matches nothing. **Retracted at comparison:** `fit_transformer` returns a `ForecastResult` rather than a tuple — that is the **tested contract** (`test_phase_c_modules`, `model_probe`), not an inconsistency; and `fit_batched_lstm` returning `{}` is correct | Qlib `pytorch_lstm.py`/`pytorch_transformer.py` (early stopping + grad clip reported as already borrowed; unverifiable here). Plan: `plans/m10-lstm-transformer-plan.md` |
| **M11** | Particle filter | `fit_particle_filter` | **DONE.** The estimator is CORRECT — systematic resampling (`(i+u)/n`, CDF inversion) and the `n_eff < n/2` trigger both match the standard scheme, and measured on 20 rolling origins the filter **beats drift 0.670445 vs 0.915792** (0.732x). **The reported error measured a different estimator:** the validation loop did `pf_state = clean[t-1]; pred = pf_state + drift; pf_state = clean[t]` — a drift predictor that assigns the OBSERVATION to the state, so no particle ever entered it. Proof: the RMSE was identical to a pure drift predictor to **10 decimal places** and invariant to `n_particles` (10→5000) and `process_noise` (0.001→0.5), always 0.7502437051. **M2/M3 class — the error was wrong, not missing.** Also fixed: `fitted` was never set (a working model reported as unfitted), `mae` left nan, forecast key was the placeholder `'target'`, and horizon labels were `1d..Nd` instead of `HORIZONS`. Now the metric is a real error surface: n_particles 10/100/500 → 2.00/0.95/0.68, noise 0.005/0.2 → 0.62/1.34. Donors `filterpy`/**`particles`** are both **ABSENT** locally and none is needed: the algorithm matches the textbook scheme, so no dependency was added | specification-based (systematic resampling + ESS trigger); `filterpy`/`particles` not installed. Plan: `plans/m11-particle-filter-plan.md` |
| **M12** | Conformal | `conformal.py` (5 calibrator classes) | **REFUTED — the calibrators are correct.** MAPIE's "already a dependency, unused" claim verified true (`requirements.txt:37`, installed, zero code refs). Measured: `ConformalCalibrator` delivered 0.8475/0.9150/0.9650 for nominal 0.80/0.90/0.95 (conservative, the safe direction, per the finite-sample `ceil((n+1)(1-α))/n` correction), widths 2.528/3.477/4.149 vs theory 2.563/3.290/3.920. `AdaptiveConformalCalibrator` closed-loop converges to effective 0.915 / empirical 0.895 against a 0.90 target, width 1.566 vs theory 1.645. `QuantileRegressionCalibrator`'s magnitude feature **responds** (width 2.3624 at `\|resid\|`=min → 28.3911 at max). **Three of my own diagnoses retracted**, including one where I read a dropped output row as a constant result. A fix I wrote was measured zero-effect and **reverted**; M12b withdrawn. Only the unfitted `±10%` fallback is recorded as a labelled placeholder | MAPIE 1.3.0 (installed, unused by design — the four calibrators are self-contained). Plan: `plans/m12-conformal-plan.md` |
| **M13** | Copula | `copula.py` (`copulae`) | `copulae`; empirical/Kendall-tau fallback (planned in `4-model-redesign`) |
| **M14** | Regime detection | `regime_detector.py` (HMM/GMM/PELT) | **DONE.** Defect: one missing optional column silently disabled the HMM. `volatility_21d` absent → `np.full(n, nan)` → the conjunction mask `~isnan(X).any(axis=1)` eliminated **every** row → "Insufficient observations for HMM (0 < 60)" with 400 valid returns present. Measured: WITH column 2 regimes, WITHOUT 0 regimes. `hmmlearn` genuinely rejects NaN (`ValueError: Input contains NaN`), so dropping rows is right — dropping all and blaming the data is not. **Fix:** degrade to a returns-only HMM (the behaviour `fit_gmm` already had — the HMM was the outlier), pass the donor's documented `min_covar` instead of injecting N(0,1e-6) jitter into the observations, and make the refusal message name the actual short input. **A SECOND defect surfaced only after the first fix:** the orchestrator recomputed `valid_ret & ~isnan(volatility)` in TWO places (the assignment and `_order_regimes_by_mean_return`), so a successful degraded fit failed to align ("HMM output length mismatch (400 vs 0 valid)") and raised IndexError. Fixing only the first site left the second live. Now the mask is threaded via `_hmm_mask`. **Retracted:** my claims that pelt/bcp and gmm also degraded were probe artifacts — they were `fitted=True` in both cases | `hmmlearn` 0.3.3 `GaussianHMM` (NaN contract + `min_covar` read and executed); `ruptures`. Plan: `plans/m14-regime-detector-plan.md` |
| **M15** | Sensitivity | `sensitivity.py` (Sobol) | SALib; Morris screening (planned in `4-model-redesign`) |
| **M16** | Feature selection | `feature_selector.py` (Boruta/PIMP/mRMR) | `BorutaShap`; `mlfinlab`; Qlib `contrib` |
| **M17** | DTW analogs | `dtw_analogs.py` | `tslearn`; `dtaidistance` |
| **M18** | Cycle decomposition | `cycle_decomposition.py` | `statsmodels` STL; SSA (`aj-cloete/pssa`) |
| **M19** | Genetic optimizer | `genetic_optimizer.py` | Optuna (already a dependency) |
| **M20** | OHLC predictor | `ohlc_predictor.py` | Parkinson/Garman-Klass (`arch`); QuantLib barrier maths |
| **M21** | Survival / Cox | `compute_cox_survival_score`, timeline | `lifelines`; `pydts` (discrete-time, `github-research-multi-frequency...md`) |
| **M22** | Financial health (Altman/Beneish) | `financial_health.py` | Altman 1968, Beneish 1999 — **standard formulas**, plus the config defect fixed this session |
| **M23** | Graph risk / game theory | `graph_risk.py`, `game_theory.py` | networkx algorithms; Cournot/Stackelberg specs |
| **M24** | Walk-forward | `walk_forward.py` + `segment_plan.py` | Qlib `RollingGen` + `DatasetH.segments` — **partially taken this session** |
| **M25** | PID controller | `pid_controller.py` | `simple-pid` (anti-windup — **already borrowed** per the confidence-band plan) |

### P2 — verified fine, no donor needed

| Model | Why |
|---|---|
| `baseline_ema`, `baseline_zero` | trivial by design; a baseline is *supposed* to be naive |
| `pattern_detector` | candlestick rules; deterministic, no statistical claim |
| `trading calendar` / freq constants | our own domain; Qlib's `D.calendar` needs an exchange DB we do not have |

---

## The procedure for each model (same as the Monte Carlo review)

**[D] This is the part that matters — the list is worthless without it.**

1. **Read ours** — the entry point, its signature, its return, and every consumer.
   Grep for what it *claims* to do in its docstring and check the code does it.
2. **Read theirs at source** — raw.githubusercontent, not docs or recall. Note the
   exact file and function.
3. **List the differences** — not "theirs is better" but *what theirs does that
   ours does not*, and vice versa. Some differences are deliberate (recorded
   rejections like `init_instance_by_config`).
4. **Measure ours** — a fixture where a correct implementation and a wrong one
   give different answers. For M2 that was "compare the forecast to the last
   actual across targets of different magnitude", which produced the 2365× result.
5. **Classify** — `CORRECT`, `WRONG (measured)`, `UNWIRED`, `UNMEASURED`, or
   `DIFFERENT BY DESIGN`.
6. **Only then plan the port**, with a before/after gate.
7. **Record in `RESEARCH_STATE.md`** with the evidence, so the next session does
   not redo steps 1-4.

## What "integrating from experts" actually means here

**[D]** Two rules learned from the Monte Carlo experience:

- **Take the structure, not the code.** The tf-quant borrowings that worked were
  *seams* (draws as a parameter), *identities* (prefix sum = matrix product), and
  *separations* (sampling vs valuation). The one that failed was a seam built but
  never connected — structure without wiring is decoration.
- **A port is not done until a production path reaches it.** The acceptance test
  for any borrowed mechanism is: *does a pipeline run exercise it?* If the answer
  is "only its own unit test", it is `UNWIRED`, not `DONE`.

## Immediate next action

**M1 and M2 are the two with measured evidence of being wrong.** M1's plan exists
(`plans/ensemble-real-f02-f03-plan.md`) and its step-1 gate has been executed. M2
(`global_lightgbm`) is new this session and has no plan yet.

M5 (the draws seam) is a small, well-understood wiring fix with an existing
distribution gate.