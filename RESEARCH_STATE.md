# RESEARCH STATE — Operator 1 (abdh0saifelden2-debug/whatisyourname)

**Read this file first on resume, before any other action.**

This exists because of a specific, repeated failure: every piece of research in
this project has lived in conversation context, so a fresh session has to re-read
128 plan files and 127 commits to rebuild state, and findings that were verified
in one session were re-derived (or mis-stated) in the next. The
`python-experiment-audit` skill's first non-negotiable is *"resume from files, not
memory"*; this is that file.

---

## STATUS

```
STATUS: running — F02/F03/F09/F15/F24/F25 + M2/M3/M6-M11 fixed; M4/M9/M12 refuted; M13-M25 triaged (only M14 has a defect); O1-O7 done; test instrumentation ported from Qlib
BRANCH: feature/qlib-contracts-r1  (44 commits ahead of main, all CI-green)
MAIN:   f938cdb (untouched; nothing merged)
TREE:   clean
CI:     see tests.yml runs on the branch head
```

## Provenance

| Field | Value |
|---|---|
| Repo | `abdh0saifelden2-debug/whatisyourname` (public) |
| Working copy | `/home/manem/Downloads/whatisyourname-main` |
| Audited commit | `feature/qlib-contracts-r1` head |
| Baseline main | `f938cdb` |
| Python | `.venv/bin/python` (3.12); **never** system `python3` (that was a recorded mistake) |
| Full suite | GitHub CI, **not** this laptop (2011 Latitude XT3) |
| Ruff | `ruff check .` + `ruff format --check .` — both mandatory, on every change |
| Run from | repo root; scratch under `$ALPHACODE_SCRATCH_DIR` |

## Hard constraints (user-stated, do not violate)

1. **Never read `.png` files** — crashes the session. Red line.
2. **Always use ruff**, and **fix pre-existing issues**, not merely note them.
3. **Full suite runs on CI**, never locally.
4. **Plan first, then implement** — and plan from *read code*, never from docs or diagrams alone.
5. **Read all code files** relevant to a claim before making it.
6. **Per-model rule (user-mandated, no exceptions):** if a model is broken, the
   **researching + listing + planning** procedures must be completed *before*
   touching code.
   - **Research** the expert implementation first: Microsoft Qlib at source, then
     Google `tf-quant-finance`, then a *named* third-party donor only if neither
     covers it. Read the files, not the docs.
   - **List** every file and the exact change.
   - **Plan**, iterating the ripple analysis until a pass yields no new findings.
   A model fix without its own plan document is a rule violation, however small the
   fix looks. The two procedures are spelled out in
   `plans/model-quality-ledger.md` ("The procedure for each model") and
   `plans/output-reporting-expert-research.md` (the research-first template).
7. **Never author a model from invention (user-mandated):** adding a model means
   *porting an expert's structure*, not writing one from first principles. Order:
   Microsoft Qlib at source, then Google `tf-quant-finance`, then a **named**
   third-party donor (arch, statsforecast, mapie, lifelines, copulae, hmmlearn,
   filterpy, SALib, Optuna, networkx ...). Cite the donor file and function in the
   plan. A model with no cited expert donor is a rule violation.
8. **Comparison before listing (user-mandated, added after M6):** when a model is judged
   to be in the wrong shape and needs editing, the research step must end with an
   explicit **side-by-side comparison** of the expert donor and *our code as it stands
   immediately before the edit*. Columns: what the donor does / what ours does / the
   difference / classification (defect, deliberate, or out of scope). Written **before**
   the listing and planning sections, so the plan is authored against the real
   difference rather than an assumed one. Proceeding to list/plan without it is a rule
   violation.
9. **No masking skips (user-mandated, after the Qlib instrumentation port):** a skip that turns
   "the model produced no result" (or any other avoidable condition) into green is forbidden.
   Skips are permitted ONLY for genuine environment limits: a live endpoint that cannot be
   reached, an optional dependency that is absent. If a skip *could* be replaced by an
   assertion, replace it. **A skip is a hole and holes look identical to passes.** Discovered
   by auditing 94 CI skips: 90 were legitimate live-network limits, 4 were mine and each one
   could have hidden a completely broken model.

---

## Verified findings ledger

`verdict` uses the audit skill's vocabulary: PASS / SUSPECT / FAIL / UNVERIFIABLE.
`oracle` says how it was checked. Everything marked PASS was executed, not reasoned.

| id | target | finding | oracle | verdict | evidence |
|---|---|---|---|---|---|
| F01 | `hedge_fund/engine.py:1551,2014` | read `forecasts["return_5d"]`, which **no writer produces**; alpha permanently 0.0, position signal always the hardcoded grade table | execution | **FAIL→FIXED** | `_derive_forward_alpha` added; 6 tests, 4 fail against pre-fix code |
| F02 | `prediction_aggregator.py:465` | `compute_bma_between_model_std` read `forecasts.get(variable)` inside the per-model loop → `Σw(fc−μ)²` identically 0 | execution | **FAIL→FIXED** | RMSE 1.0 vs 3.0 returned `0.0` for 110.0 **and** 999.0; now reads `ModelMetrics.forecast` → `6.0` (cap-bound) / `12.99` (uncapped). 17 tests |
| F03 | `prediction_aggregator.py:1053` | `ensemble_weights` computed, blended 4 ways, never multiplied a forecast | execution | **FAIL→FIXED** | weights `{0.75,0.25}` now yield `107.5` = 0.75·100+0.25·130; opt-out (`None`) byte-identical, asserted |
| F04 | `forecasting.py` HAR-RV block | `returns.dropna()` on a **numpy array** → AttributeError every run, swallowed at DEBUG → HAR-RV never ran | execution | **FAIL→FIXED** | debug log `'numpy.ndarray' object has no attribute 'dropna'`; now `fitted=True` with real forecasts |
| F05 | `cache_handler.py:438-535` | six column-registry tuples existed **byte-identical** in `types.py` and `cache_handler.py` | AST compare | **FAIL→FIXED** | `identical=True` for all six; now one object surfaced through both paths |
| F06 | `model_run_log.py` | wrote bare `NaN` tokens (`default=str` alone) → invalid JSON for any strict parser | execution | **FAIL→FIXED** | `{"v": NaN}` before; `{"v": null}` after |
| F07 | `financial_health.py:105,114,123` | Altman thresholds wired **backwards**: config-reading functions referenced by nothing, hardcoded constants used at both zone sites, comment said "use" the dead function | execution | **FAIL→FIXED** | override 3.5/2.0 now returns `(3.5, 2.0)`; previously ignored |
| F08 | `entity_discovery.py:231` | normalised `target_industry` computed and **discarded** (bare expression) → registry industry dimension dead | static + execution | **FAIL→FIXED** | NVDA now ranks semiconductors 85 above software 60 |
| F09 | `survival_regime_controller.py:70` | triage classified frozen/active; **nothing acted on it**. `get_frozen_variables` had 2 call sites, both `len(...)` in a log line | AST count + execution | **FAIL→FIXED** (`862fd51`) | frozen variables now carried forward via `fit_baseline(method="last")`; opt-in `forecasting.survival_triage` (default off, byte-identical). 31 tests, 2 of which pin the ordering bug the first implementation had. Plan: `plans/f09-frozen-variable-enforcement-plan.md` |
| F10 | `main.py` vs `backtest_runner.py` | same 17 steps applied in **different order**: positions 9-10 swapped (`peer_ranking`/`news_sentiment`) | AST extract | **SUSPECT→INVARIANT** | harmless (steps independent) but now a declared-and-tested invariant |
| F11 | `segment_plan.py` (mine) | built, correct, tested, **zero consumers** — declared but unreachable | git grep | **FAIL→FIXED** | wired to `--walk-forward`; dry run by default |
| F12 | `models/segment_plan.py` | window `train_days` counted **calendar** days (662d for ~450 rows); `SlidingPlan` train length drifted 352→354 | execution | **FAIL→FIXED** | now exact: sliding 252, expanding 516→579, test 21 |
| F13 | `backtest_runner.py --walk-forward` | `--walk-forward 999` silently **succeeded with 85 windows** | execution | **FAIL→FIXED** | `_anchors` stops at index end; now refuses with the shortfall named |
| F14 | `features/` 21 `compute_*` | **7 of 14** frame-transformers **mutate their input** — contradicts the natural assumption | measurement | **PASS (measured)** | registry flags from measurement; test re-runs it per function |
| F15 | `config/global_config.yml` | `forecasting.lstm_enabled` was **referenced 0 times** — dead config key sitting beside keys that ARE read | grep | **FAIL→FIXED** (`96744e2`) | now a **veto** (default true = no-op, so no behaviour moves); logs when it fires. 10 tests |
| F16 | `steps.py:FnStep` (mine) | `__positional__` kwarg sentinel passed as a **keyword** → wrapped function never got its 2nd arg | execution | **FAIL→FIXED** | `TypeError: missing 1 required positional argument: 'ticker'` |
| F17 | `plans/` scan | my "138 dead functions" scan had **material false positives**: flagged `timed` (documented public API, 6 doc refs) and both `_distribute_flow`/`_interpolate_stock` (docstring mentions counted as usage) | cross-check | **REFUTED** | drove the tiered-not-bulk deletion decision |
| F18 | 152 config leaves | 152 unreferenced config keys, but **5+ are data-driven** (`whale_competitors` sectors, `frequency_separator` values are iterated, not named) | family inspection | **UNVERIFIABLE** | needs per-key reading; not safe to bulk-delete |
| F19 | `cache_handler.py:1241-1383` | `_interpolate_stock`/`_distribute_flow` superseded by `*_to_index` variants, originals never removed | execution | **PASS→DELETED** | byte-identical verified on a 260-day index before deletion |
| F20 | `types.py:241` | claimed "leaf module" — **wrong**, has a function-local `config_loader` import | grep | **CORRECTED** | no cycle results; the conclusion survived, the reason changed |
| F21 | `PipelineState` | claimed "~93 fields" — **wrong**, it is 6 params / 12 assignments | inspection | **CORRECTED** | the false number came from an old scan doc; it hid candidate C1 (parquet re-read in `__init__`) |
| F22 | `cache_handler` fsync claim | I claimed a dir fsync at `:3003` — **does not exist** | grep | **CORRECTED** | S5 withdrawn from the plan |
| F23 | `src/` version of this file | `github-research-batch-a-...md` is **0 bytes in every commit since `03ed590`** | git log | **PASS** | nothing lost; no reconstruction needed |
| F24 | `monte_carlo.py:719,735,968` | tf-quant draws seam was built but not connected: both generators existed, called by nothing in production; the fallback drew inline | grep + read | **FAIL→FIXED** (`361423b`) | fallback now calls `generate_normal_draws` (byte-identical on seeds 11/22/33); `draws_factory` threaded so QMC is reachable. 10 tests |
| F25 | `forecasting.py` `_fit_global_lightgbm` | pooled ONE regression across targets spanning 10 orders of magnitude; `rmse=nan` hid it | execution | **FAIL→FIXED** (`455e0fb`) | ratios were **-2365.4** / **554890.4**; now **1.047 / 0.978 / 0.966**. RMSE now finite: close 2.49, revenue 9.41e6, fcf_yield 4.71e-4. 10 tests |
| F26 | `models/hierarchical_reconciliation.py` | I earlier reported this **ABSENT** — **wrong**. It is 310 lines and **wired** at `stage7_integration.py:589` | ls + grep | **CORRECTED** | my earlier absence claim came from a partial `find` |
| F27 | `models/monte_carlo.py` phases 2-6 | Claimed-but-unverified borrowings are **real**: `np.cumsum` barrier (`:1012`), regime path advanced across paths (`:933`), adaptive `run_monte_carlo_adaptive` (`:2477`) | read | **PASS** | see `plans/monte-carlo-adoption-review.md` |

---

## Downloaded/derived references (read at source, not recalled)

| Source | What was taken | Where recorded |
|---|---|---|
| `qlib/model/ens/ensemble.py` | `RollingEnsemble` dedup rule (`keep="last"`), `AverageEnsemble` | `plans/qlib-patterns-adoption-round-2.md` |
| `qlib/model/ens/group.py` | `Group`/`RollingGroup` group→reduce seam | same |
| `qlib/data/dataset/handler.py` | `DataHandlerLP`, `raw`/`infer`/`learn` keys, `ATTR_MAP` | same |
| `qlib/data/dataset/processor.py` | `fit`/`readonly`/`is_for_infer`, `RobustZScoreNorm`, `CSRankNorm`, `ProcessInf` | same |
| `qlib/workflow/task/gen.py` | **`RollingGen`** + `trunc_segments` → `SegmentPlan` | `plans/backtest-runner-qlib-testing-plan.md` |
| `qlib/workflow/recorder.py` | status lifecycle, artifacts-by-name, code-at-start | same |
| `qlib/model/base.py` | `BaseModel.predict`, `__call__` sugar | `plans/qlib-structure-round3-plan.md` |
| `qlib/log.py` | `TimeInspector.logt` | same |

---

## Open work, in priority order

| # | Item | Blocker / next action |
|---|---|---|
| 1 | ~~**F02 + F03** — make the ensemble real~~ **DONE** (`f920fd8`) | Plan: `plans/ensemble-real-f02-f03-plan.md`. Opt-in default is byte-identical; RMSE-finiteness filter proven load-bearing by the step-1 gate. Remaining: measure the before/after on a real run to quantify the widening |
| 2 | ~~**F09** — make `frozen` actually skip models~~ **DONE** (`862fd51`) | Design needed no new decision: the docstring already defined frozen as carry-forward. Opt-in, so nothing moves until a deliberate decision. Tier-3 reduced subset is still open and separately recorded |
| 3 | ~~**F15** — `lstm_enabled` dead key~~ **DONE** (`96744e2`) | Wired as a veto over the batched-LSTM path. Scope stated in the log line: transformer and per-variable LSTM fallbacks are unaffected |
| 4 | **F18** — 152 config leaves | Per-key reading required; do NOT bulk-delete |
| 5 | ~~**M2 (`global_lightgbm` scale bug)**~~ **DONE** (`455e0fb`) | Per-series `SeriesScale` normalisation + a real holdout RMSE. Plan: `plans/m2-global-lightgbm-fix-plan.md`. Before: ratios -2365 / 554890. After: 1.047 / 0.978 / 0.966 |
| 5b | ~~**M5 (draws seam unwired)**~~ **DONE** (`361423b`) | Factory threaded because `effective_n` is halved under antithetic and the two calls use different path counts; an array cannot serve both. Equivalence asserted byte-exact |
| 6 | Tier 3 dead code (25 documented + 103 docstring'd) | **Deliberately excluded.** `timed` false positive proves the scan is unsafe to drive deletion |
| 6 | `insider_filings`, `effective_coverage`, `n_residuals`, `_emit_done` | Kept deliberately: family members / property surfaces. Reasoning in `0d82822` |
| 7 | Rung 3 proper — adopt `ordered_steps` at **35 call sites** | The only change that can move published numbers today; parity gate now exists to catch divergence |
| 8 | ~~**M3 (HAR-RV)**~~ **DONE** | Two defects: published `forecast().variance` (== sigma2, a constant) instead of `.mean`; and rmse left NaN, which hid it. Donor `bashtage/arch` 8.0.0 read at source. Plan: `plans/m3-har-rv-correctness-plan.md` |
| 9 | ~~**O1/O2**~~ **DONE** (`79d5fb1`) | Qlib `risk_analysis(mode=)`; annualisation through `freq_constants` (8 sites, 5 files, weekly error 2.20x) |
| 10 | ~~**O3/O5**~~ **DONE** (`43dad24`) | HAR read `forecast().variance` (== sigma2, constant) instead of `.mean`; now varies by horizon with a real holdout RMSE |
| 11 | ~~**M4**~~ **REFUTED** (`6e2c66f`) | The distributional model was CORRECT: forecast is the conditional mean, sigma is a separate field. The ledger row and the code comment were both inverted |
| 12 | ~~**O4**~~ **DONE** (`93d142e`) | `prediction_turnover` ported from Qlib `_pred_turnover` |
| 13 | ~~**O6/O7**~~ **DONE** (`0dbb66e`) | `analysis_record.py` (Qlib `RecordTemp` contract) + `metrics_registry.py`; first adopter `write_report` |
| 14 | **O8** — Qlib `_group_return(N)` | group returns, long-short, long-average; open |
| 15 | ~~**M6 (Kalman)**~~ **DONE** | Model correct; one defect: it compacted NaN out of the timeline while its docstring promised native handling. `UnobservedComponents` accepts NaN directly (`nobs=300`). Plan: `plans/m6-kalman-nan-handling-plan.md` |
| 16 | ~~**M7 (GARCH)**~~ **DONE (partial)** | `fit_garch` correct incl. `.variance` (opposite of M3 — model-specific!). GARCH-MIDAS was **78x too small** (double /1e4); now ratio 1.254. Exog misalignment 69/98 fixed. **M7c DONE**: ARX needs future exog; hold-last policy supplied (measured immaterial, 0.000% vs trailing-mean) |
| 17 | ~~**M8 (VAR)**~~ **DONE** | VAR correct; the **fallback** silently substituted AR(1) and reported `fitted=True, error=None`. Now named `ar1_fallback` with the reason carried. AR(1) measured only **1.02x** worse — reporting was the defect, not accuracy |
| 18 | ~~**M9 (ETS/fast ensemble)**~~ **DONE** | ETS correct. **Four of my claims refuted** by measurement (season_length harmless, no silent AutoETS failure, metrics aligned, full window already scored). One fix: ETS failure DEBUG→WARNING |
| 19 | ~~**M10 (LSTM/Transformer)**~~ **DONE (contract locally, internals in CI)** | `torch` ABSENT locally but **PRESENT in CI** (`requirements.txt:57`) — my "unverifiable" claim was wrong and CI caught it. Fixed: fallback discarded its reason; `_ar_models` listed two names nothing emits. Retracted: `fit_transformer`'s `ForecastResult` is the tested contract |
| 29 | ~~**Post-run reporting**~~ **DONE** | Qlib's record shape: `run_manifest.py` gives the run its own `list()`/`check()` (27 artifacts were written and the completion event carried only `message="exit 0"`); `run_summary.md` rolls up stage timing from events that already existed. Manifest observes the filesystem, never tracks writes. Plan: `plans/post-run-reporting-plan.md` |
| 30 | ~~**`suppress()` handler bug**~~ **FIXED** (`39a561d`) | Found by a CI failure I did NOT cause directly, and did not dismiss as a flake. `suppress()` selected root handlers with `[h for h in handlers if h._op1_console] or list(handlers)` — so once ANY console handler existed, every other root handler (FileHandler, ProgressHandler, pytest's caplog) stayed unfiltered. Reproduced: before importing `main`, suppressed records vanished; after, `noisy:` leaked. That is why `test_suppress_drops_matching_records` passed alone and failed in CI — CI's order had already imported `main`, whose MODULE-SCOPE `_setup_logging()` installs handlers. Now filters every root handler |
| 20 | ~~**M11 (particle filter)**~~ **DONE** | Estimator correct (beats drift 0.732x); the **reported error measured a drift predictor** — identical to 10 dp and invariant to `n_particles` 10→5000. Now a real error surface |
| 21 | ~~**M12 (conformal)**~~ **REFUTED** | All calibrators measurably correct (coverage conservative; adaptive converges; QRC feature responds). **3 of my diagnoses retracted**; a zero-effect fix reverted; M12b withdrawn |
| 22 | ~~**M13–M25 triage**~~ **DONE** | `tests/test_model_triage.py`: **10/10 pass, 0 skip**. Nine of my first ten tests were my own API/field errors. Two skips were real preconditions, not passes. Plan: `plans/m13-m25-triage-plan.md` |
| 22b | ~~**M7c (GARCH-X future exog)**~~ **DONE** | `ARX.forecast()` requires `x=` with exogenous regressors and the call never passed it, so `garch_x` had never run. Hold-last policy supplied; measured `model='garch_x'`, `error=None` for the first time. Shape: 2-d for one exog, 3-d for several. Plan: `plans/m7c-garch-x-exog-forecast-plan.md` |
| 23 | ~~**M14 (regime detector)**~~ **DONE** | Fixed: degrades to a returns-only HMM instead of disabling detection; `min_covar` from the donor; refusal message names the short input. A SECOND defect (two sites recomputing the 2-feature mask) surfaced only after the first fix. Plan: `plans/m14-regime-detector-plan.md` |
| 24 | M13, M15–M21, M23 | **Triage PASS — leave alone.** They do their stated job |
| 25 | ~~**Test instrumentation**~~ **DONE** | Replaced my invented skip-audit registry with **Qlib's actual structure** (`plans/test-instrumentation-qlib-port-plan.md`): Qlib has NO skip gatekeeping — it uses `tests/pytest.ini` markers + **two CI passes** (`-m "not slow"` / `-m "slow"`, both required) + `collect_ignore`. Ported those, plus `call_try_kwargs` from `qlib/utils/mod.py:237-243`. **Removed 4 masking skips** ("unavailable" → failing assertion). Verified split: 2748 fast + 4 slow = 2752 total |
| 26 | ~~**O8 (group returns)**~~ **DONE** | Qlib `_group_return`: added `long_short` (top−bottom quintile) and `long_average` (top−mean) to `cross_sectional_ic`, surfaced in the report. **Sign convention is the trap** — ours labels ascending so it is `qN−q1`, Qlib sorts descending and writes `Group1−GroupN`; both directions asserted. Not ported: Qlib's positional slicing (ours handles ties) |
| 27 | ~~**O8b (group-return charts)**~~ **DONE** | Qlib's cumulative-by-group and spread-distribution figures need a **date axis**, which O8's aggregate lacked — so added `quantile_spreads_by_date` / `long_short_by_date` / `long_average_by_date` and the two charts. Both return `None` on aggregate-only reports rather than a flat line. Plan: `plans/o8b-group-return-charts-plan.md` |
| 28 | **Standing rule 9 — no masking skips** | A skip that converts "the model produced nothing" into green is forbidden. Skips are only for environment limits (live network, absent optional dep), and the fix for an avoidable one is to delete it, not to register it |

## Execution boundary

- **Local**: targeted test files, `ruff`, AST/grep measurement, dry runs.
- **CI**: the full suite. `gh run watch <id>` and wait.
- **Never**: full suite locally; `.png` reads.

## Ledger hygiene

Append a row when a finding is verified or refuted. Update `STATUS` at every stop.
A finding that exists only in conversation does not exist.
