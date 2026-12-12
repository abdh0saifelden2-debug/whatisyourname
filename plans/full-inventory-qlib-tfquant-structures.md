# Full inventory: everything in Qlib and tf-quant-finance, with a verdict

*2026-12-10. Exhaustive read of `microsoft/qlib` (`qlib/` and `qlib/contrib/`) and
`google/tf-quant-finance` (`tf_quant_finance/`). Every module is listed. The
verdict column is grounded in a grep of *our* tree, not a guess — where it says
"we have X", that was verified.*

Legend: **ADOPT** = worth taking · **HAVE** = we already do the equivalent ·
**N/A** = solves a problem we do not have · **NOTE** = idea worth recording,
not code.

---

## PART A — Qlib

### A1. `qlib/data` — data layer

| Module | What it provides | Ours | Verdict |
|---|---|---|---|
| `handler.py` | `DataHandlerABC.fetch(selector, level, col_set, data_key)`; keys `raw`/`infer`/`learn` | `cache_handler.CacheHandler.fetch(data_key)` with the same three keys | **HAVE** (adopted) |
| `processor.py` | `Processor.fit/__call__`; `is_for_infer()`; `readonly()` | `cache_handler.Processor` protocol with `apply`/`is_for_infer` | **HAVE** (adopted) |
| `loader.py` | `DataLoader` abstraction over one source | — | **N/A** (one source; ceremony) |
| `utils.py` | `fetch_df_by_index`, `fetch_df_by_col` | direct pandas indexing | **N/A** |
| `weight.py` | sample reweighting in the dataset layer | `compute_regime_sample_weights`, `compute_regime_training_weights` | **HAVE** |
| `cache.py` | `ExpressionCache`, `MemCache`, `MemCacheExpire`, `CacheUtils.acquire/reader_lock/writer_lock` (Redis locks) | per-run parquet + `state_*.pkl` | **N/A in the Redis form**; see NOTE-1 |
| `storage/` | `FileStorage` / `Storage` for instrument data | our parquet cache | **HAVE** |
| `pit.py` | `<period_time>` → `<observe_time>` collapse; `P` operator; **raises on future reference** | our `merge_statements` + `LookAheadError` | **HAVE** — same model, independently arrived at |
| `filter.py` | `NameDFilter`, `ExpressionDFilter` — declarative instrument filters | — | **N/A** (single instrument) |
| `inst_processor.py` | `InstProcessor` — per-instrument transforms | — | **N/A** |
| `ops.py`, `expression_parser.py` | the Alpha158/360 expression engine (`Ref`, `Mean`, `Std`, ...) | `derived_variables.py` (104 columns, imperative) | **NOTE-2** |
| `_libs/` | C++ rolling operators | pandas/numpy | **N/A** |
| `client.py`, `data.py`, `base.py` | provider wiring | our PIT clients | **HAVE** |
| `dataset/__init__.py` | `DatasetH`, named `segments` (`train`/`valid`/`test`) | `walk_forward.Segments` | **HAVE** (adopted) |

### A2. `qlib/model` — model layer

| Module | What it provides | Ours | Verdict |
|---|---|---|---|
| `base.py` | `Model.fit(dataset)` / `predict(dataset, segment)` | `fit_*(series) -> (forecast, metrics)` | **HAVE** (looser) |
| `ens/ensemble.py` | generic ensemble over a model list with weights | `prediction_aggregator.py` | **HAVE** |
| `ens/group.py` | group-wise ensembling (`Group` abstraction, leader/worker) | — | **NOTE-3** |
| `interpret/base.py` | `FeatureInt` — a model exposes feature importance through one interface | `explainability.py`, `feature_selector.py` (no shared interface) | **NOTE-4** |
| `meta/model.py`, `meta/dataset.py`, `meta/task.py` | meta-learning scaffolding | — | **N/A** |
| `riskmodel/shrink.py` | Ledoit-Wolf style covariance shrinkage | `hierarchical_reconciliation` has MinT shrinkage; `monte_carlo` uses raw `.corr()` | **ADOPT (small)** — see D1 |
| `riskmodel/poet.py` | POET factor covariance for large panels | — | **N/A** (4 variables, not 3000) |
| `riskmodel/structured.py` | structured/sparse covariance | — | **N/A** |
| `trainer.py` | `Trainer`, `TrainerR`, `TrainerRM`, `DelayTrainerR` — task queue over a MongoDB backend | stage runner + checkpoints | **N/A** (multi-machine) |
| `utils.py` | `ConcatDataset`, `IndexSampler` | — | **N/A** |

### A3. `qlib/backtest` — simulation layer

| Module | What it provides | Ours | Verdict |
|---|---|---|---|
| `exchange.py` | `Exchange` — order matching, price limits, round lots, **trading calendar** | no order simulation | **N/A**; calendar part is NOTE-5 |
| `account.py` | `Account` — cash, positions, valuation | — | **N/A** |
| `position.py` | `Position` — lot bookkeeping, cost basis | — | **N/A** |
| `executor.py` | `BaseExecutor` — trade decision → order → fill, with cost models | — | **N/A** |
| `decision.py` | `BaseTradeDecision` | — | **N/A** |
| `signal.py` | `SignalRecord` — wraps a prediction as tradable signal | — | **N/A** |
| `report.py` | `PortfolioMetrics`, risk analysis | our report layer | **N/A** |
| `profit_attribution.py` | decompose PnL by decision | — | **N/A** |
| `high_performance_ds.py` | `NumpyQuote` / `PandasQuote` — array-backed quote store with `lru_cache` | plain pandas frames; we have **zero** `lru_cache` in `operator1/` | **ADOPT (big)** — see D2 |
| `utils.py` | helpers | — | **N/A** |

### A4. `qlib/workflow` — experiment tracking

| Module | What it provides | Ours | Verdict |
|---|---|---|---|
| `recorder.py` | `Recorder`/`MLflowRecorder`: run id, params, metrics, artifacts, `git diff` capture | `provenance.py` (commit, branch, dirty, diff-hash) | **HAVE** (adopted) |
| `record_temp.py` | `SignalRecord`, `SigAnaRecord`, `PortAnaRecord` — the prediction→analysis contract | `prediction_ledger` + `score_runs` | **ADOPT (partial)** — see D3, D4 |
| `exp.py`, `expm.py` | experiment manager over MLflow | file-based runs | **N/A** |
| `task/` | distributed task gen/manage | stage runner | **N/A** |
| `online/` | online serving | — | **N/A** |

### A5. `qlib/utils`

| Module | What it provides | Ours | Verdict |
|---|---|---|---|
| `serial.py` | `Serializable` + `_is_kept()` — declarative "what survives pickling" | `PipelineState.PICKLE_EXCLUDED` | **HAVE** (adopted; ours is the same idea, class-level) |
| `pickle_utils.py` | safe unpickling with an allowlist | `safe_pickle.py` | **HAVE** (adopted) |
| `paral.py` | `ParallelExt`, `datetime_groupby_apply`, `AsyncCaller`, `DelayedTask/Dict/Tuple` | sequential | **NOTE-6** |
| `mod.py` | `init_instance_by_config` (string → class) | — | **N/A** (ADR-001) |
| `objm.py` | `get_callable_kwargs`, object helpers | — | **N/A** |
| `resam.py` | `resam_calendar`, `resam_ts_data`, `get_higher_eq_freq_feature` | our `cache_handler` resampler | **HAVE** — comparable; theirs is calendar-driven, ours PIT-driven |
| `index_data.py` | `IndexData`, `MultiData` — typed array containers | numpy arrays | **N/A** |
| `time.py` | calendar utilities | `pandas` | **N/A** |
| `exceptions.py` | — | — | **N/A** (ADR-002) |
| `file.py`, `data.py` | I/O helpers | — | **N/A** |

### A6. `qlib/contrib` — the model zoo and extras

| Module | What it provides | Ours | Verdict |
|---|---|---|---|
| `model/pytorch_lstm.py` | LSTM with **validation early stop + best-state restore + grad clip 3.0** | `fit_lstm` — had none of the three | **ADOPTED — 3 real bugs fixed** |
| `model/pytorch_transformer.py` | Transformer, same discipline | `fit_transformer` — had no early stopping | **ADOPTED** |
| `model/pytorch_tra.py` | **TRA**: router trained on its own historical prediction errors, Gumbel-softmax state assignment | `regime_mixer.soft_regime_predict` blends by exogenous HMM probability | **ADOPT LATER** — see D5 |
| `model/pytorch_alstm.py` | LSTM + temporal attention | — | NOTE-7 |
| `model/double_ensemble.py` | sample reweighting + feature selection across sub-models | `compute_regime_sample_weights`, `feature_selector.py` | **HAVE** (ours is regime-based, theirs loss-based) |
| `model/gbdt.py`, `xgboost.py`, `catboost_model.py` | gradient boosting wrappers | `fit_tree_ensemble` | **HAVE** |
| `model/linear.py` | linear | `fit_baseline` | **HAVE** |
| `model/tcn.py`, `localformer`, `igmtf`, `hist`, `gats`, `krnn`, `sandwich`, `sfm`, `tabnet`, `adarnn`, `add`, `general_nn` | cross-sectional architectures | — | **N/A** (panel stock ranking) |
| `model/highfreq_gdbt_model.py` | HF-tuned GBDT | — | **N/A** |
| `eva/alpha.py` | `calc_ic`, `calc_long_short_return`, **`pred_autocorr`** | IC/ICIR in `signal_ic.py`; **no prediction autocorrelation** | **ADOPT (small)** — D6 |
| `report/analysis_position/score_ic.py`, `risk_analysis.py`, `cumulative_return.py`, `rank_label.py` | report charts | `evaluation_charts.py` | **HAVE** |
| `report/analysis_model/analysis_model_performance.py` | model perf plots | `model_diagnostics.py` | **HAVE** |
| `strategy/rule_strategy.py`, `signal_strategy.py`, `cost_control.py`, `order_generator.py` | trading strategies | hedge-fund modules | **N/A** |
| `strategy/optimizer/enhanced_indexing.py`, `optimizer.py` | portfolio optimisation | — | **N/A** |
| `rolling/base.py`, `ddgda.py` | rolling retrain harness | `walk_forward.py` | **HAVE** |
| `tuner/` | hyper-parameter search (Optuna-style) | `genetic_optimizer.py` | **HAVE** |
| `meta/data_selection/` | learned data selection (sample weighting net) | — | **NOTE-8** |
| `online/` | incremental/online model updates | — | **N/A** |
| `data/handler.py`, `processor.py`, `loader.py` | contrib data pieces | ours | **HAVE** |
| `data/highfreq_*` | high-frequency data path | — | **N/A** |
| `data/utils/sepdf.py` | sample-efficient data processing | — | **N/A** |
| `workflow/record_temp.py` | contrib overrides | — | **HAVE** |
| `torch.py` | torch helpers | — | **N/A** |

---

## PART B — tf-quant-finance

| Module | What it provides | Ours | Verdict |
|---|---|---|---|
| `models/ito_process.py` | `ItoProcess` interface: `drift_fn`, `volatility_fn`, `dim()`, `dtype()` | implicit in our sampler | **NOTE-9** |
| `models/euler_sampling.py` | `sample(drift_fn, volatility_fn, times, num_samples, **normal_draws**, precompute_normal_draws, random_type)` | our `simulate_return_paths` | **ADOPTED** (draws seam) |
| `models/milstein_sampling.py` | Milstein scheme (higher order than Euler) | Euler-style exact normal steps | **NOTE-10** |
| `models/generic_ito_process.py` | drift/vol as closures | — | **NOTE-9** |
| `models/utils.py` | `generate_mc_normal_draws`, **`cumsum_using_matvec`**, `cumprod_using_matvec`, `prepare_grid` | adopted cumsum; have draws | **ADOPTED** |
| `models/valuation_method.py` | `ANALYTIC`/`MONTE_CARLO`/`FINITE_DIFFERENCE` enum | `ResampledCache.data_source` | **HAVE** (same idea) |
| `models/realized_volatility.py` | RV with explicit `PathScale.ORIGINAL/LOG` enum | `_compute_realized_vol_decomposition` (bipower, correct) | **NOTE-11** (enum guard) |
| `models/longstaff_schwartz/` | LSM early-exercise pricing | — | **N/A** |
| `models/heston`, `sabr`, `hull_white`, `cir`, `hjm`, `geometric_brownian_motion` | SDE price models | our regime-switching GBM | **PARTIAL** — ours is discrete regimes; theirs are continuous diffusions. **N/A** to adopt. |
| `models/joined_ito_process.py` | multi-factor composition | — | **N/A** |
| `black_scholes/` (`asian_prices`, `brownian_bridge`, `crr_binomial_tree`) | option pricing | — | **N/A** |
| `rates/` (`swap_curve_bootstrap`, `hagan_west`, `nelson_seigel_svensson`, `forwards`) | rates curves | — | **N/A** |
| `math/interpolation/linear/linear_interpolation.py` | piecewise linear with **`left_slope`/`right_slope` extrapolation policy** | our interpolator's flat-extrapolation edge handling | **NOTE-12** — see D7 |
| `math/interpolation/cubic/` | cubic spline | — | **N/A** (could matter for yield-like series) |
| `math/interpolation/interpolation_2d/` | 2-D interpolation (vol surfaces) | — | **N/A** |
| `math/piecewise.py` | `PiecewiseConstantFunc`, `find_interval_index` | our step-wise hold | **HAVE** (folded into the merge) |
| `math/diff_ops.py` | `diff(order, exclusive)` with an **`exclusive`** flag | `.diff()` / `.pct_change()` | **NOTE-13** |
| `math/segment_ops.py` | **`segment_cumsum`** (cumsum resetting per segment), `segment_diff` | manual `groupby(...).cumsum()` | **ADOPT** — D8 |
| `math/random_ops/sobol`, `halton` | Sobol/Halton quasi-random sequences | `scipy.stats.qmc` available, **not wired** | **ADOPT (next)** — D9 |
| `math/qmc/digital_net.py`, `lattice_rule.py`, `sobol.py` | QMC machinery | — | **N/A** (scipy covers it) |
| `math/random_ops/stateless.py` | stateless RNG (reproducible without global state) | `np.random.default_rng(seed)` | **HAVE** (same property) |
| `math/random_ops/multivariate_normal.py` | MVN over QMC sequences | `run_multivariate_monte_carlo` (Cholesky) | **NOTE-14** |
| `math/integration/` (`gauss_legendre`, `gauss_kronrod`, `simpson`, `adaptive_update`) | numerical integration | — | **N/A** (we do not integrate payoffs) |
| `math/optimizer/conjugate_gradient.py` | CG solver | scipy | **N/A** |
| `math/root_search/brent.py`, `newton.py` | root finding | scipy | **N/A** |
| `math/pde/` (grids, fd_solvers, steppers, boundary_conditions) | finite-difference PDE pricing | — | **N/A** |
| `math/gradient.py`, `jacobian.py` | autodiff conveniences | — | **N/A** |
| `math/pad.py` | padding ops | — | **N/A** |
| `math/custom_loops.py` | `while_loop` wrappers | — | **N/A** |
| `datetime/holiday_calendar.py`, `bounded_holiday_calendar.py` | **weekend mask + holiday lists + precomputed tables** for trading days | `pd.bdate_range` — weekends only, **no holidays** | **ADOPT** — D10, the biggest gap |
| `datetime/daycounts.py` | `actual_360`, `actual_365_fixed`, `thirty_360_isda`, `actual_actual_isda` | — | **NOTE-15** |
| `datetime/date_tensor.py`, `date_utils.py`, `constants.py` | date arithmetic | pandas | **N/A** |
| `utils/dataclass.py` | dataclass decorator with TF-friendly defaults | stdlib `dataclass` | **N/A** |
| `utils/shape_utils.py` | `get_shape`, `common_shape`, `broadcast_tensors` | numpy broadcasting | **N/A** |
| `utils/tf_functions.py` | TF glue | — | **N/A** |
| `types/data_types.py` | type aliases | — | **N/A** |
| `experimental/` (american_option_pricing, finite_difference, local_stochastic_volatility, instruments, io) | experimental pricing | — | **N/A** |

---

## PART C — The decisions, in priority order

## PART C-STATUS — progress log

| Item | Status |
|---|---|
| D1 covariance shrinkage / correlation guard | **DONE** — guard fixed for both branches, tolerance widened (fired 0/300 -> 300/300). Shrinkage declined with the measurement recorded. |
| D2b DataFrame fragmentation | **DONE** — defragment at both sources; 160 warnings -> 0; blocks 160 -> 2. |
| D3 IC and ICIR in the ledger | **DONE** — time-series IC + ICIR, period-collapsed. |
| D6 prediction autocorrelation | **DONE** — constant/stale detection with `constant` and `n_distinct` flags. |
| D8 `segment_cumsum` | **DONE** — vectorised (4.6x/2.8x/1.1x); both reset-per-segment sites replaced and verified identical. |
| D10 trading calendar | **REVISED to NOTE** — premise was wrong; live spine is real OHLCV and the consumer already searches forward. |
| D2a resample-prep idempotence | **DONE** — the function is called from Stage 2.0 and Stage 7.4 and rebuilt everything twice. Guard keys on caches actually saved, not the requested list (first version never fired). |
| D7 explicit extrapolation policy | **DONE** — `ExtrapolationType` (HOLD/NONE) names what four `.ffill().bfill()` sites implied. HOLD verified byte-identical. |
| D9 quasi-Monte Carlo | **DONE** — Sobol/Halton via scipy; the first (1-D reshape) formulation was wrong and worse than pseudo-random, corrected to `d=n_steps` after measuring against ground truth: 2.7x-4.4x more accurate. |
| D4 signal buckets | **HAVE** — ledger already idempotent on (run_id, variable, horizon) |
| D5 TRA | **DEFERRED** — recorded with preconditions |


### D1. Covariance shrinkage for Monte Carlo correlation (small, low risk)
`run_multivariate_monte_carlo` uses a raw sample `.corr()`. With few observations
that matrix is ill-conditioned, and we already patch it after the fact
(`if eigvals.min() <= 0: corr += eye*...`). Qlib's `riskmodel/shrink.py` shrinks
*toward* a well-conditioned target instead — the principled version of the patch.
**Adopt**: Ledoit-Wolf shrinkage before the Cholesky, keeping the current guard as
a backstop.

### D2. Array-backed data access with caching (large win, low risk)
`high_performance_ds.NumpyQuote` stores per-key array views and memoises `get_data`
with `lru_cache(maxsize=512)`. Our tree has **zero** `lru_cache`. The recurring
`PerformanceWarning: DataFrame is highly fragmented` from `derived_variables`
(seen in nearly every test run) is the same class of problem: column-at-a-time
insertion into one wide frame.
**Adopt** in two parts: (a) `lru_cache` on the hot read paths (per-frequency
resampling is recomputed today); (b) `pd.concat` the derived-variable block once
instead of ~100 `df[col] =` inserts.

### D3. ICIR as a first-class reported metric
`SigAnaRecord` reports `IC`, `ICIR = IC.mean()/IC.std()`, `Rank IC`, `Rank ICIR`.
We compute ICIR in `signal_ic.py` but the *ledger* report does not surface it.
**Adopt**: add ICIR (and rank ICIR) to the ledger summary so a signal that is
right on average but wildly unstable is distinguishable from a steady one.

### D4. Signal buckets: the `skip_existing` idea
`ACRecordTemp` has `skip_existing` so re-running an experiment does not recompute
or duplicate artifacts. Our ledger is idempotent on `(run_id, variable, horizon)`
already — **HAVE**.

### D5. TRA — temporal routing on own prediction error (modelling, later)
Detailed in `plans/qlib-tfquant-model-comparison.md`. Needs a learned backbone,
enough samples per regime, and its own before/after. **Not now**, recorded.

### D6. Prediction autocorrelation (small, genuinely missing)
Qlib's `pred_autocorr` correlates each day's prediction with the previous day's
across instruments. It catches a model that has stopped reacting — outputting
yesterday's forecast. We check input autocorrelation (`model_diagnostics`,
`prediction_aggregator`) and **never our own predictions**.
**Adopt**: compute per-variable prediction autocorrelation from the ledger
(records carry `as_of` and `point`) and report it. High autocorrelation at short
horizons = a stale model.

### D7. Explicit extrapolation policy for interpolation
tf-quant's `interpolate(x, x_data, y_data, left_slope, right_slope)` makes the
out-of-range behaviour a **declared parameter** rather than an implicit choice.
Our interpolator flattens at the edges (`.ffill().bfill()`) — correct here, but
implicit.
**Adopt (small)**: name the edge policy in the interpolator signature/docstring so
"flat extrapolation" is a decision on record, not a side effect.

### D8. `segment_cumsum` — cumsum that resets per segment (small)
We currently write `filing_change.groupby(filing_change.cumsum()).cumcount()` in
`derived_variables.py:1063` — a known-slow idiom that tf-quant exposes as a
primitive. Useful anywhere we compute a running total that must reset (per
filing period, per entity, per regime).
**Adopt**: a `segment_cumsum` helper next to the other vectorised utilities.

### D9. Quasi-Monte Carlo (next step, already planned)
`scipy.stats.qmc.Sobol` is installed; both libraries ship Sobol. A fair
comparison needs the QMC draws threaded through regime switching *and* jumps —
which the **draws seam adopted in phase 4 makes possible for the first time**.
**Adopt next**, with the measured-variance-reduction gate from the MC plan.

### D10. Trading calendar with holidays — CORRECTED: mostly not a gap

**My first assessment was wrong and is corrected here.** I wrote that
`pd.bdate_range` "corrupts per-day returns" because it keeps exchange holidays.
Checking the actual call path before implementing shows that is only half true:

- **The live spine is `quotes_df`** — real OHLCV from the PIT clients
  (`main.py` Step 4, `if not quotes_df.empty`). Real trading data has no holiday
  rows, so the production index is already correct.
- `build_date_index` / `pd.bdate_range` is the **empty-quotes fallback** and the
  horizon-forwarding helper, not the primary path.
- The holiday imprecision that *does* exist is already handled deliberately at
  the consumer: `score_runs._match_close` searches forward for the first trading
  day at-or-after the target, with a comment saying exactly why, and the ledger's
  `derive_target_date` carries the matching note.

So the premise "we have no holiday awareness anywhere" was false.

**What is genuinely still open**, and smaller than I first claimed:

- A market-specific **holiday calendar** would let `derive_target_date` name the
  exact target trading day instead of *a* business day plus a forward search.
  That is a precision improvement to one helper, not a correctness fix to the
  pipeline, and it needs a per-market calendar source for 25 markets.
- `exchange_calendars` / `pandas_market_calendars` are **not installed**, so it is
  also a new dependency rather than a pure refactor.

**Verdict revised: NOTE, not ADOPT.** Recorded rather than scheduled. The
forward-search design is a legitimate answer to the same problem, and replacing a
working approach with a dependency needs a demonstration that it is better, which
I do not have.

### NOTEs — recorded, not scheduled
- **NOTE-1** Qlib's expression cache with Redis locks solves multi-process cache
  coherence. We run one process per run; no coherence problem.
- **NOTE-2** The Alpha158 expression engine (`Ref($close,1)`, `Mean($close,20)`)
  is a declarative alternative to our imperative `derived_variables`. Interesting
  for maintainability; a rewrite of 104 columns, not a fix.
- **NOTE-3** `Group` ensembling (leader/worker over semantic groups) — we ensemble
  across variables and horizons already.
- **NOTE-4** `FeatureInt` gives one interface for "what features mattered". Ours
  are three separate modules with no shared contract.
- **NOTE-5** `Exchange` carries the trading calendar *and* price limits/round lots.
  We take only the calendar part (D10); order simulation is N/A.
- **NOTE-6** `datetime_groupby_apply` is their parallel groupby. Our per-stage work
  is sequential by design (cascading context between frequencies).
- **NOTE-7** ALSTM's temporal attention — marginal for a model that is one of six
  in a cascade.
- **NOTE-8** Learned data selection (a net that scores samples) — the natural
  successor to our regime sample weights if we ever need it.
- **NOTE-9** `ItoProcess`'s separation of drift/volatility as closures is already
  implicit in our sampler; a class hierarchy for a fixed model set buys nothing.
- **NOTE-10** Milstein is higher-order than Euler for SDEs with state-dependent
  volatility. Ours uses exact normal steps for the diffusion, so the gain is
  small; revisit only if the diffusion becomes state-dependent.
- **NOTE-11** `PathScale.ORIGINAL/LOG` forces the caller to declare scale. We had
  a related bug class (log vs simple returns) — a similar enum on the return
  helpers would prevent it.
- **NOTE-12** `left_slope`/`right_slope` is the clean form of D7.
- **NOTE-13** An `exclusive` flag on `diff` disambiguates "difference up to t" vs
  "difference including t" — a real off-by-one source.
- **NOTE-14** their MVN-over-QMC sampler is the route to correlated QMC draws if
  D9 is pursued for the multivariate path.
- **NOTE-15** Daycount conventions (ACT/360, 30/360) are for bond/swap pricing.
  We annualise with fixed 252/365; fine for equity, wrong if we ever price debt.
