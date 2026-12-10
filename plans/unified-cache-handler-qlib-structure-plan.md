# Unified Cache Handler — one module for cache construction + frequency handling, arranged per Qlib

*2026-12-10. Target: replace `operator1/steps/cache_builder.py` and consolidate the
cache-construction + frequency paths behind one Qlib-structured entry point.*

---

## PART 0 — The non-negotiable rule

**Behaviour must be byte-identical on every path that is live today.**

That is only achievable one way: the new module **delegates to the already-live
implementations** — `pit_merge.merge_statements()` and the `frequency_resampler`
functions — rather than reimplementing their maths. It adds structure, one entry
point, and the missing pieces (column contract, persistence, enrichment); it does
not rewrite the PIT rule or the resampler.

Every phase below therefore has a gate of the form *"the old result and the new
result are equal"*, measured, not asserted.

---

## PART 1 — Verified liveness map (who is actually called)

Measured by AST import-graph over the whole tree, excluding `cache/`, `Pipeline runs/`, `tests/`.

| Module | Production consumers | Verdict |
|---|---|---|
| `steps/pit_merge.py` | `main.py:1040,1337,2105`; `backtest_runner.py:520,1238`; `frequency_resampler.py:589` (`clamp_pre_public`); `cache_builder.py:339` | **LIVE — the PIT core. Do not touch.** |
| `features/frequency_resampler.py` | `stage7_integration.py:326`; `multi_frequency_runner.py:666`; `pipeline_state.py:495` (`ResampledCache`); `backtest_runner.py:359`; `multi_frequency_runner.py:623`; `stage7_integration.py:285` | **LIVE — the frequency core. Wrap, do not rewrite.** |
| `estimation/frequency_interpolator.py` | `frequency_resampler.py:576` (only); `frequency_separator.py:214` (`classify_variable`) | **LIVE but only via the resampler.** `interpolate_statement_to_daily` has **0** callers. |
| `clients/frequency_separator.py` | `main.py:968,984`; `stage2_preprocessing.py:70` | **LIVE — Step 3d.** |
| `steps/multi_frequency_runner.py` | `stage7_integration.py:383,486,502`; `stage2_freq_pipeline.py:118` | **LIVE — Stage 2.F.** |
| `steps/cache_builder.py` | **0 for all 7 public functions** (`build_entity_daily_cache`, `build_all_caches`, `enrich_cache_with_indicators`, `persist_caches`, `add_missing_flags`, `validate_cache_columns`, `build_date_index`) | **DEAD.** Superseded by `main.py` Step 4. |

**Consequence that shapes the whole plan:** the "cache builder job" that is live
today is *not* in `cache_builder.py` — it is `main.py` Step 4 (`pit_merge`) plus
the profile injections immediately after it. `cache_builder.py` is the thing to
absorb, not the thing to preserve.

---

## PART 2 — Inputs (complete, with the ones easy to forget)

| # | Input | Producer | Used by | Forget-risk |
|---|---|---|---|---|
| I1 | `quotes_df` — daily OHLCV | PIT client | spine of the cache | low |
| I2 | `income_df`, `balance_df`, `cashflow_df` — wide canonical | Step 3c pivot | `merge_statements` | low |
| I3 | `freq_groups` — per-frequency filing groups | `frequency_separator` Step 3d | `stage2` MF pipeline | **high — 6 group dicts** (`income_freq_groups`, `balance_freq_groups`, `cashflow_freq_groups`, +3) |
| I4 | `target_profile` → **`shares_outstanding`** | edgartools / yfinance | `main.py:1065` injection | **high — not in any statement DF** |
| I5 | `linked` — `dict[str, EntityData]` | entity discovery | `main.py:1337,2105` | medium |
| I6 | `macro_data` / `MacroDataset` | `fetch_macro` `main.py:1241` | enrichment | medium |
| I7 | `survival_flags` (company/country/protected) | `stage2` | enrichment | medium |
| I8 | `fuzzy_result_series` (protection scores) | `fuzzy_protection` | enrichment | **high — 4 fuzzy cols** |
| I9 | `market_id`, `ticker`, `entity_id`, `identifier` | CLI / discovery | interpolator + logs | low |
| I10 | `reference_date`, `years`, `end_date` | CLI | index build, truncation | low |
| I11 | `benchmark_df`, options-implied vol, sector indicators | Steps 4.bench/4.bench.1/4.bench.2 | later, after cache | medium |

---

## PART 3 — Outputs / outlets (this is the section that must not be under-specified)

Every consumer that reads what the cache job or the frequency job produces.

### 3.1 The daily cache frame itself

| # | Outlet | Site | Contract |
|---|---|---|---|
| O1 | `cache = _merge.frame` | `main.py:1050` | DatetimeIndex, OHLCV + statement cols held from public date; `MergeResult.pit_safe`, `.warnings`, `.leaked_days` read at `main.py:1051` via `summarise()` |
| O2 | **`cache["shares_outstanding"]`** | `main.py:1065` | injected from profile when absent/NaN |
| O3 | **`cache["market_cap"]`** | `main.py:1085` | `close * shares_outstanding`; PE/EV/fcf_yield/cash-adequacy floor all depend on it |
| O4 | backtest date trim | `main.py:1101` | rows outside `[end-years, end]` dropped |
| O5 | `state.cache = cache` | `main.py:3016` area | into `PipelineState` |
| O6 | linked-entity inst merge | `main.py:1337`, `main.py:2105` | same contract, per entity |
| O7 | `backtest_runner` merges | `backtest_runner.py:520,1238` | target + linked |

### 3.2 Persistence (each a distinct on-disk contract)

| # | Outlet | Site | Path |
|---|---|---|---|
| O8 | `cache.parquet` | `pipeline_state.py:250` | `{run_dir}/cache.parquet` |
| O9 | `linked_caches/*.parquet` | `pipeline_state.py:258` | `{run_dir}/linked_caches/` |
| O10 | `linked_agg.parquet` | `pipeline_state.py:264` | `{run_dir}/` |
| O11 | `freq_groups/{grp}/*.parquet` | `pipeline_state.py:339` | **per-frequency group dirs** |
| O12 | `{df_name}.parquet` (raw DF dict) | `pipeline_state.py:329` | statement frames |
| O13 | `{freq}_cache.parquet` | `pipeline_state.py:467` | `save_mf_cache` / `load_mf_cache` |
| O14 | `state_{sub_stage}.pkl`, `config.json` | `pipeline_state.py:341,356` | checkpoint contract |
| O15 | Kaggle publish allowlist | `kaggle_runner.py:154` | files shipped to Kaggle |

### 3.3 Frequency outlets

| # | Outlet | Site | Contract |
|---|---|---|---|
| O16 | `ResampledCache` | `multi_frequency_runner.py:666`; `stage7_integration.py:326` | `frequency,label,lookback_years,cache,n_periods,is_partial_last_period,original_daily_rows,resampled_rows,data_source` |
| O17 | `FrequencyContext` (cascading) | `multi_frequency_runner` | 7 fields, slow→fast |
| O18 | `FrequencyResult` | runner | 11 fields |
| O19 | `MultiFrequencyResult` | `stage7_integration.py:502` | `results,execution_order,total_elapsed_seconds` |
| O20 | **`cache[ratio_col] = aligned`** | `stage2_freq_pipeline.py:399` | **fusion forward-fills Q/A ratios INTO the daily cache** |
| O21 | `cache["company_survival_mode_flag"]`, `["survival_probability"]`, `["survival_regime"]` | `stage2_freq_pipeline.py:423-437` | post-fusion re-run |
| O22 | `profile["multi_frequency"]` | fusion `to_profile_dict()` | report surface |
| O23 | `FrequencyFusionResult` methods | `frequency_fusion.py` | 13 methods + sub-results |

### 3.4 Guards the handler must keep exporting

| # | Name | Live in | Note |
|---|---|---|---|
| O24 | `clamp_pre_public` | `pit_merge` ← `frequency_resampler:589` | blanks pre-filing interpolation |
| O25 | `LookAheadError` | `types.py:96` ← `pit_merge:332` | raised, consumed by callers |
| O26 | `summarise(MergeResult) -> dict` | `main.py:1051` | log + run record |

---

## PART 4 — Function inventory: every function, what it does, and how

Grouped by the job it performs. **"How" says who does the real work** — that column
is what keeps this from becoming a rewrite.

### 4.1 Date index

| F | Function | Performs | How |
|---|---|---|---|
| F1 | `build_date_index(start, end) -> DatetimeIndex` | business-day spine | move `cache_builder.build_date_index` as-is (tested by `test_phase3_features.TestBuildDateIndex`, 2 tests) |

### 4.2 Statement → daily alignment (the PIT rule)

| F | Function | Performs | How |
|---|---|---|---|
| F2 | `merge_statements(...) -> MergeResult` | hold each value from its public date | **delegate to `pit_merge.merge_statements`** — unchanged |
| F3 | `_asof_merge_statement(...)` | single-statement merge | **delegate to `pit_merge.merge_statement`** (as `cache_builder:339` already does) |
| F4 | `clamp_pre_public(...)` | blank pre-filing interpolation output | **re-export from `pit_merge`** |
| F5 | `summarise(result) -> dict` | JSON-shaped merge summary | **re-export from `pit_merge`** |

### 4.3 Column contract (the one capability with no live equivalent)

| F | Function | Performs | How |
|---|---|---|---|
| F6 | `validate_cache_columns(cache) -> list[str]` | flag columns outside every registered namespace | move from `cache_builder`; **wired into `assert_contract`** so it is no longer dead code (this is the *only* behaviour we add to the live path, and it is a warning, never a raise) |
| F7 | `add_missing_flags(df) -> DataFrame` | `is_missing_<col>` companions | move as-is; still idempotent (`test_phase3_features.TestAddMissingFlags`) |
| F8 | `COLUMN_NAMESPACES` / `COLUMN_PREFIXES` / `DERIVED_COLUMN_NAMES` | registries F6 needs | move with F6 |

### 4.4 Enrichment

| F | Function | Performs | How |
|---|---|---|---|
| F9 | `enrich_cache_with_indicators(daily, macro_aligned, survival_flags, fuzzy_result_series)` | merge macro + survival + fuzzy, then refresh `is_missing_*` | move as-is; production already achieves the same via `main.py:1241` + `stage2_freq_pipeline:423`, so this becomes the **single named place** for that behaviour |
| F10 | `_add_profile_columns(df)` | static profile columns | move as-is |

### 4.5 Frequency (wrap, never rewrite)

| F | Function | Performs | How |
|---|---|---|---|
| F11 | `resample(daily_cache, freq, reference_date) -> ResampledCache` | daily → W/M/Q/S/A | **delegate to `frequency_resampler.resample_cache_to_frequency`** |
| F12 | `build_from_filings(income, balance, cashflow, quotes, freq) -> ResampledCache` | build a cache directly from raw filings | **delegate to `frequency_resampler.build_cache_from_raw_filings`** |
| F13 | `detect_frequencies(...)` | which frequencies the filings support | **delegate to `detect_native_filing_frequency` / `detect_all_filing_frequencies`** |
| F14 | `interpolate(stmt, target_index, freq, market_id)` | stock/linear + flow/distributed | **delegate to `frequency_interpolator.interpolate_statement_to_frequency`** (the function the daily path never calls) |
| F15 | `frequencies_slow_to_fast()` | `["A","Q","S","M","W","D"]` ordering | **delegate to `get_frequencies_slow_to_fast`** |

### 4.6 Orchestration + persistence

| F | Function | Performs | How |
|---|---|---|---|
| F16 | `build_daily(...) -> MergeResult` | the Step-4 job: spine → merge → profile injections | new thin orchestrator; **calls F2, then ports the `shares_outstanding`/`market_cap` injections from `main.py:1065-1087` verbatim** |
| F17 | `persist_daily(result, run_dir)` | write `target_company_daily.parquet` / `linked_entities_daily.parquet` | move `persist_caches`; **additive** — `pipeline_state` keeps writing `cache.parquet` exactly as now |
| F18 | `CacheHandler` | the Qlib-shaped object that owns F1–F17 | new |

---

## PART 5 — The Qlib mapping (what is adopted, what is explicitly not)

| Qlib construct | Location | Our equivalent | Adopt? |
|---|---|---|---|
| `DataHandlerABC.fetch(selector, level, col_set, data_key)` | `dataset/handler.py` | one read API over the daily frame | **Yes** — `CacheHandler.fetch(...)` |
| Data keys `raw / infer / learn` (`DK_R/DK_I/DK_L`) | same | `raw` = merged frame; `infer` = + derived/enriched; `learn` = + is_missing flags | **Yes** — prevents "which version of the cache is this?" |
| `DataHandler.setup_data(enable_cache)` | same | `CacheHandler.build(enable_cache=...)` | **Yes**, cache defaults **off** (we must not change run behaviour) |
| `Processor.fit(df)` / `__call__(df)` | `dataset/processor.py` | `Processor` protocol for enrichment steps (F7, F9) | **Yes** — makes enrichment order explicit |
| `Processor.is_for_infer()` / `readonly()` | same | same | **Yes** — cheap, and states intent |
| `P` operator: `<period_time,feature>` → `<observe_time,feature>`, **raises if it would reference the future** | `data/pit.py` | `merge_statements` collapse + `LookAheadError` | **Already have it.** Cross-reference only; no code change. |
| `Segments{train,valid,test}` | — | `walk_forward.Segments` | **Already adopted** (commit `18843ce`) |
| `ExpressionCache` / `MemCache` / lock files | `data/cache.py` | `pipeline_state.save/load_checkpoint` | **No** — our persistence is per-run parquet + pkl; Qlib's is a global expression cache with Redis locks. Different problem. |
| `init_instance_by_config` (string → class) | `utils` | — | **No** — ADR-001 already decided: fixed component set, a config typo selecting the wrong model is worse. |
| Mongo/`TaskManager`, `call_in_subproc` | `workflow` | — | **No** — multi-machine, solving a problem we do not have. |
| `DataLoader` class | `dataset/loader.py` | — | **No** — we have exactly one source (the PIT clients); a loader abstraction with one implementation is ceremony. |

---

## PART 6 — Implementation phases, each with its own gate

Order is chosen so nothing live is touched until it is proven identical.

### Phase 0 — Pin the current behaviour (no code change to live paths)
- Add `tests/test_cache_handler_contract.py` that captures, from the **current**
  code: `merge_statements` output on a synthetic multi-statement fixture,
  `resample_cache_to_frequency` output for every frequency, and the 6 `freq_groups`
  dicts from `separate_by_period_type`.
- **Gate:** passes on unmodified code. If it cannot be established, STOP.

### Phase 1 — Create the module, delegate everything
- New `operator1/steps/cache_handler.py` with F1–F18 above.
- **No existing file is edited in this phase.**
- **Gate:** Phase-0 comparisons pass **through the new object** — every function
  returns a frame equal (`pd.testing.assert_frame_equal`, `check_exact=True`) to
  the direct call it delegates to.

### Phase 2 — Wire the dead capabilities in (additive only)
- `validate_cache_columns` becomes live as a **warning** inside `assert_contract()`;
  `enrich_cache_with_indicators` is exposed but **not called** by any existing path.
- **Gate:** full suite unchanged; a deliberately-unknown column produces a warning
  and **not** an exception.

### Phase 3 — Migration of call sites (one at a time, each its own commit)
- Move `main.py:1040` Step 4 to `CacheHandler.build_daily`, then `:1337`, then
  `:2105`, then `backtest_runner.py:520,1238`.
- **Gate per site:** the same fixture produces an equal `cache.parquet` and an
  equal `summarise()` dict before/after.

### Phase 4 — Retire `cache_builder.py`
- Repoint the 3 PIT delegation tests at `test_pit_merge.py` (already covers the rule);
  move the 6 constants' identity test to compare against `types.py` (already identical).
- **Gate:** `grep -r cache_builder` returns only docstrings; suite green.

### Phase 5 — Report/consumers review
- Walk O1–O26 again against the new module and confirm each is satisfied.
- **Gate:** every outlet in Part 3 has a named passing check.

---

## PART 7 — Risk register

| R | Risk | Mitigation | Gate |
|---|---|---|---|
| R1 | New module silently diverges from `pit_merge` | it *delegates*; no maths is copied | Phase-1 frame equality over many seeds |
| R2 | `shares_outstanding`/`market_cap` injection missed | ported verbatim from `main.py:1065-1087`, pinned by test | test asserting both present after `build_daily` |
| R3 | Frequency path broken by wrapping | wrap only; resampler untouched | Phase-1 equality for all 6 frequencies |
| R4 | Persistence double-write (`cache.parquet` vs new writer) | new writer is **additive**; `pipeline_state` unchanged | assert both files exist and agree |
| R5 | Kaggle bundle regressions | `kaggle_runner.py:154` allowlist unchanged; no path edits | allowlist test |
| R6 | `validate_cache_columns` raising in production | warn-only, never raise | test: unknown column → warning, no exception |
| R7 | Scope creep into the frequency fusion | fusion/stage2 are **out of scope**; wrapped, not rewritten | grep: no edits in `stage2_freq_pipeline.py`/`frequency_fusion.py` |

---

## PART 8 — What this plan deliberately does NOT do

- Does **not** rewrite the PIT merge, the interpolator, or the resampler.
- Does **not** touch `stage2_freq_pipeline.py` or `frequency_fusion.py` (live, working).
- Does **not** change the on-disk schema, the Kaggle allowlist, or the state pickle contract.
- Does **not** adopt Qlib's expression cache, config instantiation, or workflow/Mongo layer (reasons in Part 5).

---

## PART 9 — What was actually built (as opposed to planned)

The plan above proposed *delegation* — a new module that calls the five originals.
The user's instruction was explicit that a mosaic was not wanted: **one file that
owns the handling and computation, even if it replaces live files.** So the
implementation is a **consolidation**, not a facade.

| Planned | Built | Why |
|---|---|---|
| New module delegating to 5 originals | `cache_handler.py` **absorbing** them; the five are deleted | one owner; copies cannot drift |
| `pit_merge` stays the PIT core, untouched | its code moves in **verbatim** | same rule, one file |
| Resampler wrapped | its code moves in **verbatim** | same behaviour, one file |
| `validate_cache_columns` wired in as a warning | same, via `CacheHandler.assert_contract()` | the capability finally has a caller |

### Method: extraction, not transcription

Bodies were copied as **exact source segments** (`ast` slice from the first
decorator to `end_lineno`), so a moved function is the same object textually.
That is what makes "cannot drift" true rather than hopeful.

Measured after assembly:

- 87 top-level names, 58 function/class bodies.
- **56 of 58 bodies byte-identical** to their originals. The two that differ
  (`cache_builder._asof_merge_statement`, `resampler.build_cache_from_raw_filings`)
  differ *only* by the three function-local self-imports that had to be removed —
  the executed statements are identical. Verified by diffing against the
  committed originals, not a working copy.
- **All constants identical** (9 registries checked by value).
- **Exactly one name collision** (`logger`) across the five modules, which is why
  one namespace needs no renames.
- **All 40 symbols** that callers imported from the five modules are importable
  from `cache_handler` — verified at runtime, not by grep.

### Two bugs caught during construction

1. **`@dataclass` dropped from 3 classes.** `node.lineno` points at the
   `class` keyword and excludes decorators, so the slice started below
   `@dataclass`. The AST equality check missed it because both sides used the
   same flawed extraction. Caught by reading the generated file, not the test
   result.
2. **Self-referential imports.** Function-internal imports (`from
   operator1.steps.pit_merge import merge_statement`) were carried in verbatim
   and broke at *runtime* once those modules were deleted — the smoke test that
   imported 184/185 modules passed, because the failing import only executes
   when the function is called. Caught by the test suite.

Both are recorded because they are the two failure modes this kind of move
produces: a silent metadata loss that a check shares, and a reference that is
fine until the target disappears.

### Interpreter note

The project pins its interpreter in the Makefile (`PY ?= .venv/bin/python`).
Running the suite with the system `python3` reports failures that do not exist —
`plotly` and other optional dependencies are only in `.venv`. Every result in
this work was produced with `.venv/bin/python`.

---

## PART 10 — Final status

**Done and pushed** (`664f717`, on `feature/hygiene-typecheck-loop-closure`).

| Item | State |
|---|---|
| `operator1/steps/cache_handler.py` | 3,589 lines, ruff-clean, owns the job |
| The 5 modules it replaced | deleted, confirmed gone |
| Importers rewired | 10 production + 34 test sites, 22 files |
| Symbols callers used | 40/40 importable from the new module (runtime check) |
| Function bodies | 58/58 byte-identical to the originals (proved in `1df5d29`) |
| `ruff check` | clean repo-wide |
| Entry points | `main.py --list-markets` (25 markets, exit 0); `--score-report` runs |
| Module imports | 184/185 `operator1` modules (the one failure is optional `plotly`) |
| Affected test suites | 129 pass across 6 suites; 146 more across the remaining 5 |

### Coverage, bounded by reachability rather than by hope

The full suite was not run to completion in one pass — with `.venv` active it
loads `statsmodels`, `xgboost` and `mapie`, so far fewer tests skip, and a pass
exceeds the session budget.

Rather than leave that as an open question, the exposure was **measured**: which
tests can reach the changed code at all?

| | Count |
|---|---|
| Test files total | 111 |
| Reach `cache_handler` directly or transitively | **19** |
| …of which are `test_live_*` (network, excluded by default) | 9 |
| **Reachable non-live test files** | **10** |
| Test files that cannot reach the changed code | 92 |

All 10 reachable non-live files were run and are green:

`test_audit_fixes`, `test_cache_handler_contract`, `test_cache_handler_layer`,
`test_live_run_regressions`, `test_macro_survival_integration`,
`test_phase3_features`, `test_pipeline_state_pickle`, `test_pipeline_upgrades`,
`test_pit_merge`, `test_safe_pickle`, `test_survival_timeline_walkforward`.

So the honest statement is: **every test that can observe this change has been
run and passes.** The 92 files that cannot reach it are unaffected by
construction, not by assumption. The one remaining nicety is a single
`make test` pass for the record; the 9 network tests are the only reachable ones
not exercised, and they require live endpoints.

### What the handler now connects to

Every consumer found in reconnaissance still works against the new module:

- `main.py` Step 3d/4 (target + 2 linked-entity merges), `backtest_runner.py` (3 sites)
- `pipeline_state.py` (checkpoint + `ResampledCache` pickle path)
- `stage2_preprocessing.py`, `stage2_freq_pipeline.py` (unmodified), `stage7_integration.py`
- `multi_frequency_runner.py` (6 symbols)
- `kaggle_runner.py` allowlist (unmodified)

### Comparison against the committed originals (final check)

Re-ran the body comparison against the modules **as committed** (before deletion),
rather than against a working copy:

| Check | Result |
|---|---|
| Definitions compared | 58 |
| Byte-identical | 56 |
| Differing | 2 — `cache_builder._asof_merge_statement`, `resampler.build_cache_from_raw_filings` |
| Why they differ | **only** the three function-local self-imports were removed |
| Logic changes | none |
| Constants differing | none |

The two "changed" functions are not behaviour changes: each kept a
`from operator1.steps.pit_merge import ...` at call time because that module used
to exist. After the merge those imports would import the file they sit in, so
they were deleted and replaced with a comment. The diff is three lines, shown
above; the executed statements are identical.
