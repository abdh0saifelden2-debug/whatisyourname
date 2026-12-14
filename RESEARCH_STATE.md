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
STATUS: COMPLETE on all defects; Rung 3 adoption UNBLOCKED (declared required_args + provide=) but not switched on -- needs a real-run byte-identical gate
BRANCH: feature/qlib-contracts-r1  (55 commits ahead of main, all CI-green)
MAIN:   f938cdb (untouched; nothing merged)
TREE:   clean
CI:     two marker passes, both required (Qlib's model): -m "not slow" and -m "slow"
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
| F18 | config leaves | **"152" REFUTED by re-measurement** (F17 lesson: my scans carry false positives). AST scan over 15 files: 2779 leaves = 2412 NAMED + 290 DATA-DRIVEN + **77 UNREAD**, and most UNREAD are structural artifacts (list items, nested sub-keys consumed as whole structures), so 77 is an UPPER BOUND. Real finding: `country_survival_rules.yml` was **never loaded** and its header falsely claimed `survival_mode.py` read it — deleted after rescuing 4 thresholds that existed only there. A second dead file (`canonical_fields.yml`, 677 lines / 99 entries) is recorded as **known-dead, not deleted** (unreferenced but not redundant) | AST scan + per-key diff | **DONE** (`643cc65`) | Plan: `plans/f18-config-leaf-triage.md`; guard: `tests/test_config_reachability.py` |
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

*Rewritten 2026-12-14 after an audit found this table contradicting itself: row 14 still read
"O8 … open" while rows 26-27 recorded O8 as DONE, and rows 29-30 sat out of sequence between 19
and 20. This file exists so a fresh session can resume, so a contradiction in it is a defect, not
a cosmetic issue. Revised again 2026-12-15: the rung 3 blocker was removed after that
rewrite, so the table below distinguishes what is closed, what was unblocked, and the
one step still deliberately not taken.**

### Status of the last two items

Both are closed as *findings*, and the rung 3 blocker has since been removed in work that
followed the rewrite. No item below is open:

| # | Item | Blocker / next action |
|---|---|---|
| 1 | ~~**F18** — config leaves~~ **DONE** (`643cc65`) | The "152" was wrong: re-measured 77 UNREAD (mostly structural). Removed `country_survival_rules.yml` (never loaded, header lied) after rescuing 4 thresholds that existed only there. `canonical_fields.yml` recorded as **known-dead, not deleted** — unreferenced but not redundant. Plan: `plans/f18-config-leaf-triage.md` |
| 2 | ~~**Rung 3**~~ **DONE — and the framing was WRONG** | Measured before adopting: driving all 17 steps through `ordered_steps` gives **14 OK, 3 TypeError**, and the 11 "successes" ran with **silently absent inputs** (`compute_news_sentiment` skipped its news fetch; `compute_peer_ranking` had no caches). The registry registers every step `FnStep(kwargs={})` while real call sites pass 1–4 per-run locals. So adoption would BREAK 3 steps and under-feed 11 — blocked on **argument plumbing, not order**. The order half was already solved (`MAIN_PIPELINE_ORDER` + 4 passing parity tests + one declared inversion). Plan: `plans/rung3-adoption-measured-plan.md`; guard: `tests/test_rung3_adoption_blockers.py` |
| 3 | ~~**Rung 3 unblocking**~~ **DONE** (`cd8d30b`, `2af5481`) | The blocker is removed. `FnStep.required_args` declares what a step cannot run without, so `apply()` refuses with a *named* reason instead of the wrapped function's bare TypeError. `FnStep.degrades_without` declares the optional inputs whose absence **silently skips work** -- measured as 12 steps with defaulted params, 7 of which genuinely skip (news fetch, peer ranking, macro quadrant, buying power, institutional flow, event calendar, geographic metrics). `run_steps(provide=)` ports Qlib's `cls_kwargs` and binds per run via `dataclasses.replace`, so a second run cannot inherit the first's inputs |
| 4 | **Rung 3 step 4 -- switching the 35 call sites over** | **Not done, deliberately.** The gate now EXISTS: `test_run_steps_is_byte_identical_to_manual_sequencing` proves `run_steps` output equals manual sequencing exactly (17 steps, `DataFrame.equals`, not a tolerance). What it does NOT prove is that production output is unchanged for every real input -- that needs a full pipeline run against real data, which no local cache supports (`cache/mf/M_cache.parquet` is 14 monthly rows; the daily caches are gone). So step 4 remains a decision for someone with runnable data |

**One claim I got wrong and corrected:** I said the byte-identical gate "needs a real run this session cannot produce". The gate needs the *property*, not the production data -- so it is now a passing test. The stronger claim (production output unchanged) does still need real data, and that is what remains open.

### Deliberately NOT work (decisions already taken, recorded so they are not reopened)

| Item | Decision and reason |
|---|---|
| Tier 3 dead code (25 documented + 103 docstring'd) | **Excluded.** The `timed` false positive proves the scan is unsafe to drive deletion (F17) |
| `insider_filings`, `effective_coverage`, `n_residuals`, `_emit_done` | Kept: family members / property surfaces. Reasoning in `0d82822` |
| Qlib's mlflow `recorder` | Not adopted — we have `cache/` + JSONL; a second artifact store is a cost, not a feature (O7) |
| Qlib's positional bucket slicing | Not ported — `pd.qcut` on ranks handles ties, theirs does not (O8) |
| Qlib `filterwarnings` block | Not ported — blanket filters hide real deprecations; the `fillna(method=)` defect (M7) was visible only because nothing was filtered |
| M12b (QRC magnitude feature) | **Withdrawn**, not deferred — the feature measurably responds; there was no defect to fix (M12) |
| M15-M23 deep calibration | Triage passed their *stated purpose*. Deeper calibration is a **separate, larger pass** and needs the user to name which model matters most |

### Closed work, chronological (all CI-verified)

| Ref | What | Commit |
|---|---|---|
| F02 + F03 | ensemble real: BMA variance, applied weights | `f920fd8` |
| F09 | survival triage enforces `frozen` | `862fd51` |
| F15 | `lstm_enabled` wired as a veto | `96744e2` |
| M2 | `global_lightgbm` scale bug (ratios -2365/554890 → 1.047/0.978/0.966) | `455e0fb` |
| M5 / F24 | Monte Carlo draws seam connected | `361423b` |
| M3 / O3 / O5 | HAR published `sigma2`; real holdout RMSE | `43dad24` |
| O1 / O2 | one accumulation convention; annualisation via `freq_constants` | `79d5fb1` |
| O4 | `prediction_turnover` from Qlib `_pred_turnover` | `93d142e` |
| O6 / O7 | `RecordTemp` declare-then-verify + metric registry | `0dbb66e` |
| M4 | **REFUTED** — distributional model was correct | `6e2c66f` |
| M6 | Kalman models gaps instead of deleting the timeline | `7f692dd` |
| M7 | GARCH-MIDAS 78x unit error; GARCH-X exog alignment | `ccf8c7d` |
| M8 | VAR admits AR(1) substitution | `78e62bf` |
| M9 | **mostly refuted** — 4 of 5 claims died; ETS DEBUG→WARNING | `931e211` |
| M10 | neural fallbacks keep their reason; `_ar_models` dead entries | `8a014c3` |
| M11 | particle filter's error measured a drift predictor | `5cfffc2` |
| M12 | **REFUTED** — all calibrators correct, 3 diagnoses retracted | `a26d9fd` |
| M13-M25 | triage: 10/10 pass, 0 skip | `0703816` |
| — | test instrumentation ported from Qlib (markers + two CI passes) | `663a407` |
| — | 4 masking skips removed | `d9ace00` |
| M14 | HMM disabled by one missing optional column (+ a second defect behind it) | `576200e` |
| O8 | long-short / long-average group spreads | `733a8fd` |
| O8b | per-date series + Qlib's two remaining figures | `6cad0c1` |
| M7c | GARCH-X can forecast (hold-last future exog) | `051d16a` |
| — | post-run inventory + `run_summary.md` | `a944a6a`, `07a07c1` |
| — | `suppress()` left non-console root handlers unfiltered | `39a561d` |

## Completion verification (2026-12-14)

The ledger claims every item closed. That claim is now backed by an executed check rather than
prose:

| Check | Result |
|---|---|
| New test files from this engagement | **23**, all present |
| Fast suites run **together** (ledger/charts/report/config/rung3) | **122 passed** |
| Model suites run **together** (frozen/HAR/Kalman/GARCH/VAR/ETS/neural/particle/M14) | **98 passed** |
| Merge with `main` | **0 conflicts** |
| Files both `main` and this branch changed | **0** |
| `ruff check` / `ruff format --check` | clean, 440 files |
| Branch | `57` commits ahead of `main` (`f938cdb`, untouched) |

Run **together**, not just individually, because a suite that passes alone can still fail under
another's global state — which is exactly what the `suppress()` bug did earlier in this
engagement.

## Execution boundary

- **Local**: targeted test files, `ruff`, AST/grep measurement, dry runs.
- **CI**: the full suite. `gh run watch <id>` and wait.
- **Never**: full suite locally; `.png` reads.

## Ledger hygiene

Append a row when a finding is verified or refuted. Update `STATUS` at every stop.
A finding that exists only in conversation does not exist.
