# Complete Data Flow and Model Contract Map

*Sections 1-4 (current data flow): verified 2026-12-03.*
*Appendix (S1-S45 fix log): historical record, kept as written.*

Every model in the Operator 1 pipeline, from raw cache construction through
report generation, with expected vs actual inputs, outputs, and operations.

**Measured facts (2026-12-03):**
- **46** sub-stages are registered in `operator1/stages/runner.py`
  (`_build_registry()`). Stage 1's 11 sub-stages live separately in
  `backtest_runner._SUBSTAGE_ORDER` because they run before a `PipelineState`
  exists. Earlier revisions of this document said "30 sub-stages"; that was the
  count before the Stage 2 frequency pipeline and the Stage 7.5 HF split landed.
- **25 markets** registered (`python main.py --list-markets`).
- **161,571** lines of Python total; `operator1/` is 123,240 of that.

**Legend:**
- OK = expected matches actual
- FIXED = was broken, now fixed in this PR
- NOTE = minor observation

---

## Phase A: Cache Construction

### A1. Canonical Translator -- `pivot_to_canonical_wide()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | Long-format DataFrame with `canonical_name`, `value`, `report_date`, `filing_date` columns | Same -- PIT clients output canonical long format | OK |
| **Output** | Wide-format DataFrame: one row per `report_date`, columns = canonical field names (revenue, total_assets, etc.) | Same -- pivot + merge filing_date from latest filing per report_date | OK |
| **Operation** | Pivot long to wide using `report_date` as row key, `canonical_name` as column key, `value` as cell value | Same | OK |

### A2. Cache Builder -- `operator1/steps/pit_merge.py` (one implementation)

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `quotes_df` (OHLCV), wide `income_df`, `balance_df`, `cashflow_df` | Same | OK |
| **Output** | Daily cache DataFrame with DatetimeIndex (OHLCV spine) + statement columns held from each public date | Same -- `merge_statements()` joins onto a `base` frame | OK |
| **Operation** | 1. Set OHLCV as the daily spine. 2. Per statement: resolve the public date, dedup, select numeric columns, hold each value from its public date, then join. 3. First-statement-wins for duplicate column names. | Same -- `merge_statements()` / `merge_statement()` | OK |
| **Merge key** | `filing_date` when present, else `report_date` (warned loudly). There is no mode switch. | Implements this. |
| **Callers** | `main.py` (target + linked entities), `backtest_runner.py` (target + linked entities), `cache_builder._asof_merge_statement` | All six delegate here |

**History (2026-12):** this step used to be an inline block in `main.py`, *and* a
separate function in `steps/cache_builder.py`, *and* a third copy in
`backtest_runner.py`, *and* a fourth in the linked-entity fetch, *and* a fifth in
`backtest_runner`'s linked-entity fetch, *and* a sixth in the frequency
resampler. They disagreed. Measured on one synthetic filing, the `cache_builder`
merge and the live inline merge differed on **51 of 140 rows, by up to 96.9**,
and the live one attached values from the period end -- up to a quarter before
the filing existed.

The previous version of this table claimed the `report_date` key was correct
because "report_date <= filing_date always". That reasoning is backwards: the
inequality is what makes `report_date` the *leaky* key. A statement is knowable
on its `filing_date`; keying on the earlier date is look-ahead by definition.

**One policy, no knobs.** Earlier revisions exposed `--pit-mode`, `interpolate`
and `strict_pit`; every combination produced a different answer from the same
input, which is how the copies drifted. All three are gone. The merge is always
point-in-time, and interpolation is not reachable from it.

**Interpolation is look-ahead by construction.** `_distribute_flow()` spreads a
period total across that period's days, so it fills days before the filing.
Measured: 89 of 89 pre-filing days carried a value, and a later filing changed
an earlier day's value (513.19 vs 500.00 on 2023-04-03). The daily merge no
longer interpolates. The same leak existed in
`frequency_resampler.build_cache_from_raw_filings()` (41 pre-filing rows
measured) and is clamped there with the shared `clamp_pre_public()`.

**Entry-point defaults.** `main.py` and `run.py` both defaulted to
`report_date`, and `run.py` unconditionally forwarded `--pit-mode`, so the
interactive runner silently overrode the safe default on every run. Both now
have no mode to select.

### A3. Data Reconciliation -- `reconcile_financial_data()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | Raw `income_df`, `balance_df`, `cashflow_df` from PIT client | Same | OK |
| **Output** | Cleaned DataFrames + reconciliation_report dict | Same | OK |
| **Operation** | 1. Normalize field names to canonical schema. 2. Validate filing_date >= report_date (fix time-travel). 3. Remove duplicate filings (keep latest amendment). 4. Detect stale data (>180 days). | Same -- all 4 steps implemented | OK |

---

## Phase B: Macro Data and Quadrant

### B1. Macro Provider -- `fetch_macro()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `country_code`, `secrets`, `years` | Same | OK |
| **Output** | Dict of `{indicator_name: pd.Series}` with indicators: gdp, inflation, interest_rate, unemployment, currency | Same -- routes to per-region macro API (FRED, BCB, Banxico, etc.) | OK |
| **Operation** | Fetch 5 standard macro indicators from the appropriate regional API for the given country | Same | OK |

### B2. Macro Mapping -- `fetch_macro_data()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `country_iso2`, `macro_raw` dict | Same | OK |
| **Output** | `MacroDataset` object with `.indicators` dict and `.missing` list | Same | OK |
| **Operation** | Wrap raw macro dict into structured MacroDataset container for downstream modules | Same | OK |

### B3. Macro Quadrant -- `compute_macro_quadrant()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `cache` DataFrame, `macro_data` (MacroDataset) | Same | OK |
| **Output** | cache (+ macro_quadrant columns), `macro_quadrant_result` with `latest_quadrant` and `stability_score` | Same | OK |
| **Operation** | Classify macro environment into quadrant based on GDP growth vs inflation trends | Same | OK |

---

## Phase C: Feature Engineering

### C1. Derived Variables -- `compute_derived_variables()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache DataFrame with `close`, financial statement columns | Same | OK |
| **Output** | cache + **~96 derived columns** across 24 computation stages + `is_missing_*` and `invalid_math_*` flags (~222 total columns) | Same | **ENHANCED (2026-05-01)** |
| **Operation** | 24 stages: 1. Returns/risk. 2. Solvency. 3. Liquidity. 4. Interest coverage. 5. Cash reality. 6. Profitability. 7. ROA. 8. Valuation. 9. TTM/growth. 10. Volume. 11. Per-share. 12. Technical indicators (ADX, OBV, BB, MACD via `ta`). 13. Recovery time. 14. Beta vs benchmark. 15. Earnings quality (Sloan accruals, SUE, PEAD). 16. Realized vol decomposition (bipower variation, jump detection). 17. Merton distance-to-default. **NEW stages (2026-05-01):** 18. Market microstructure (Corwin-Schultz spread, Kyle lambda, Parkinson/Yang-Zhang vol, volume clock). 19. Stationarity (fractional differentiation, Hurst exponent, autocorrelation, momentum 12-1, idiosyncratic vol, earnings revision proxy). 20. Credit risk (cash burn rate, debt maturity pressure, CCC=DSO+DIO-DPO, Altman Z momentum, covenant proximity). 22. Tail risk (skewness, kurtosis, tail ratio, max daily loss, vol-of-vol). 24. Forensic accounting (revenue-receivables divergence, capex-depreciation ratio, soft asset ratio, OCF ratio). All use `safe_ratio()`. | Same | **ENHANCED** |

### C2. Survival Mode -- `compute_company_survival_flag()` + `compute_cox_survival_score()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache with `current_ratio`, `debt_to_equity_abs`, `fcf_yield`, `drawdown_252d` | Same | OK |
| **Output** | `cache["company_survival_mode_flag"]` -- integer Series: 1=survival, 0=normal. `cache["survival_probability"]` -- continuous 0-1. **NEW**: `cache["cox_survival_score"]` -- Cox PH data-driven hazard score | Same | OK |
| **Operation** | OR of 4 conditions + sigmoid probability + **Cox PH hazard via `lifelines.CoxPHFitter`** (blended 0.4*sigmoid + 0.6*cox) | Same -- thresholds loaded from config. Cox PH learns hazard ratios from the company's own distress episodes | **ENHANCED** |

### C3. Hierarchy Weights -- `compute_hierarchy_weights()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache with survival_mode_flag | Same | OK |
| **Output** | cache (+ `hierarchy_tier1_weight` through `hierarchy_tier5_weight`), `weights` dict | Same | OK |
| **Operation** | Compute per-tier weights based on survival mode. In survival: tiers 1-2 get higher weight. In normal: equal weights. | Same | OK |

### C4. Fuzzy Protection -- `compute_fuzzy_protection()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `sector` string, `gdp` float (optional) | Same | OK |
| **Output** | cache + `fuzzy_protection_degree` (0-1), `fuzzy_sector_score`, `fuzzy_protection_label` | Same | OK |
| **Operation** | Fuzzy logic: compute sector strategicness membership, economic significance (market_cap/GDP), policy responsiveness (rate cuts). **Aggregate via scikit-fuzzy Mamdani rule engine with 11 interaction rules** (fallback: fuzzy OR max). | Same | **ENHANCED** |

### C5. Financial Health -- `compute_financial_health()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `hierarchy_weights` dict | Same | OK |
| **Output** | cache + `fh_liquidity_score`, `fh_solvency_score`, `fh_stability_score`, `fh_profitability_score`, `fh_growth_score`, `fh_composite_score`, `fh_composite_label`, `fh_altman_z_score`, `fh_altman_z_zone`, `fh_beneish_m_score`, `fh_beneish_flag`, `fh_runway_months`; `fh_result` (FinancialHealthResult) | Same | OK |
| **Operation** | 1. Per-tier scoring (expanding percentile rank normalization). 2. Weighted composite (uses hierarchy_weights). 3. Altman Z-Score (5 coefficients from 1968 paper). 4. Beneish M-Score (8 coefficients from 1999 paper). 5. Liquidity runway (cash / monthly burn rate). 6. **Adaptive PE/EV caps** (Log-Normal P99.5 + Tukey Extreme Fence + MAD consensus, replacing fixed 200/100 caps). | Same | **ENHANCED** |

### C6. Entity Discovery -- `discover_linked_entities()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `target_profile`, `gemini_client` (LLM), `pit_client`, `secrets` | Same | OK |
| **Output** | `relationships` dict: `{group_name: [entity_list]}` (competitors, suppliers, customers, etc.) | Same | OK |
| **Operation** | Ask LLM to identify linked entities (competitors, suppliers, customers, financial institutions) for the target company | Same | OK |

### C7. Linked Aggregates -- `compute_linked_aggregates()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `target_daily` cache, `linked_daily` dict of entity caches, `entity_groups` dict | Same | OK |
| **Output** | `linked_agg_df` DataFrame with columns like `competitors_avg_return_1d`, `suppliers_median_volatility_21d`, etc. | Same -- merged into main cache | OK |
| **Operation** | For each entity group, compute mean/median of key variables across group members, aligned to daily index | Same | OK |

### C8. Peer Ranking -- `compute_peer_ranking()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `linked_caches` dict | Same | OK |
| **Output** | cache + `peer_*` columns, `peer_ranking_result` | Same | OK |
| **Operation** | Compute percentile rank of target vs peers for key variables | Same | OK |

### C9. News Sentiment -- `compute_news_sentiment()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `gemini_client` (LLM, optional), `symbol` string | Same | OK |
| **Output** | cache + `sentiment_*` columns, `sentiment_result` | Same | OK |
| **Operation** | 1. Fetch news via gnews/feedparser. 2. Score sentiment via LLM (if available) or **VADER** (handles negation, intensity, context) or keyword fallback. 3. Write daily sentiment score to cache. | Same | **ENHANCED** |

### C10. Filing Calendar -- `analyze_filing_calendar()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `market_id` string | Same | OK |
| **Output** | `filing_calendar_result` with `expected_frequency`, `detected_frequency`, `expected_filings_2yr`, `actual_filings_2yr`, `coverage_ratio`, `latest_filing_age_days`, `is_stale`, `stale_threshold_days`, `gaps` list | Same | OK |
| **Operation** | 1. Detect filing frequency from cache date patterns (quarterly, semi-annual, annual). 2. Count expected vs actual filings in 2-year window. 3. Compute coverage ratio. 4. Detect staleness (latest filing age vs market-specific threshold). 5. Identify filing gaps. | Same | OK |
| **Profile** | Stored in `profile["filing_calendar"]` with all fields | Same | OK |

### C11. Graph Risk -- `compute_graph_risk_metrics()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `target_isin` (or ticker), `relationships` dict from entity discovery | Same | OK |
| **Output** | `graph_risk_result` with `n_nodes`, `target_degree_centrality`, network topology metrics | Same | OK |
| **Operation** | Build network graph from entity relationships. Compute degree centrality, PageRank, **edge-weighted contagion** (revenue/supply exposure), **CoVaR** (conditional value-at-risk per linked entity), **SRISK** (capital shortfall under stress). Identify systemically important connections. | Same | **ENHANCED** |
| **Profile** | Stored via `_available_dict(graph_risk_result)` | Same | OK |

### C12. Game Theory -- `analyze_competitive_dynamics()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `target_cache`, `competitor_caches` dict of linked entity caches, `target_name` | Same -- now passes `competitor_caches=linked_caches` | OK |
| **Output** | `game_theory_result` with Cournot/Stackelberg analysis, `competitive_pressure`, `market_structure` | Same | OK |
| **Operation** | Cournot quantity game, Bertrand price game, Stackelberg leadership, CR4 market structure, competitive pressure index | Same | OK |
| **Profile** | Stored via `_available_dict(game_theory_result)` | Same | OK |

### C13. Economic Planes -- `classify_economic_plane()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `sector` string, `industry` string | Same | OK |
| **Output** | Dict with `primary_plane` (one of 5 planes), `secondary_planes` list | Same | OK |
| **Operation** | Map sector/industry to one of 5 economic planes from the Sudoku framework: Real Economy, Financial, Technology, Resources, Services. Used for plane-aware model weighting in pre-forecasting synergies. | Same | OK |
| **Profile** | Stored in `profile["economic_plane"]` | Same | OK |

### C14. OHLCV Provider (fallback) -- `fetch_ohlcv()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `ticker` string, `market_id` string | Same | OK |
| **Output** | `quotes_df` DataFrame with date, open, high, low, close, volume columns | Same | OK |
| **Operation** | When the PIT filing API does not provide price data (most don't -- SEC EDGAR, DART, etc.), fetch OHLCV from a free-tier source: yfinance (global fallback), or per-region wrappers (pykrx for Korea, baostock for China, twstock for Taiwan, nselib for India). | Same | OK |
| **Note** | OHLCV source is tracked separately in `profile["meta"]["ohlcv_source"]` | Same | OK |

### C15. Options Signals -- `compute_options_signals()` (NEW -- 2026-04-18)

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `ticker`, `market_id` | Same | OK |
| **Output** | cache + `put_call_ratio`, `risk_reversal_25d`, `iv_skew`, `vix_term_structure`, `skew_index`, `variance_risk_premium`; `options_signal_result` | Same | OK |
| **Operation** | Fetches full options surface via yfinance. Computes 6 forward-looking features: put/call OI ratio, 25-delta risk reversal, OTM/ATM IV skew, VIX/VIX3M term structure, CBOE SKEW index, variance risk premium (IV30 - RV21). These are leading indicators -- institutional positioning visible in options before price moves. | Same | OK |
| **Location** | `operator1/features/options_signals.py` (~539 lines) | | |
| **Profile** | Stored in `profile["options_signals"]` via `result.to_profile_dict()` | Same | OK |

### C16. Cross-Asset Sector Rotation Signals -- `compute_cross_asset_signals()` (NEW -- 2026-04-18)

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `sector` string | Same | OK |
| **Output** | cache + `sector_relative_strength`, `sector_rank_12m`, `sector_dispersion`, `yield_curve_10y2y`, `usd_momentum_21d`, `cross_asset_stress`; `cross_asset_result` | Same | OK |
| **Operation** | Tracks 11 sector ETFs + Treasury yields + USD + gold via yfinance to detect institutional capital rotation before it hits individual stocks. Computes relative strength, rank, dispersion, yield curve slope, USD momentum, composite stress index. | Same | OK |
| **Location** | `operator1/features/cross_asset_signals.py` (~427 lines) | | |
| **Profile** | Stored in `profile["cross_asset_signals"]` via `result.to_profile_dict()` | Same | OK |

### C17. Event Calendar Features -- `compute_event_calendar_features()` (NEW -- 2026-04-18)

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `ticker`, `filing_calendar_result`, `reference_date` | Same | OK |
| **Output** | cache + `days_to_next_event`, `event_uncertainty_premium`, `fomc_proximity`, `earnings_proximity`, `event_density_30d`; `event_calendar_result` | Same | OK |
| **Operation** | Tracks known upcoming events (FOMC meetings, estimated earnings, political dates from `config/event_calendar.json`) and computes proximity features that adjust prediction confidence. Used by conformal for interval widening near events and by PEAD for drift decay. | Same | OK |
| **Location** | `operator1/features/event_calendar.py` (~338 lines) | | |
| **Profile** | Stored in `profile["event_calendar_signals"]` via `result.to_profile_dict()` | Same | OK |

### C18. Behavioral Signals -- `compute_behavioral_signals()` (NEW -- 2026-05-01)

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache (requires `inst_flow_momentum` from Step 5.inst, `beta_252d` from derived_variables) | Same | OK |
| **Output** | cache + `anchoring_52w_high`, `anchoring_52w_low`, `disposition_effect_proxy`, `attention_spike`, `lottery_characteristics` | Same | OK |
| **Operation** | 5 behavioral finance signals: 52-week high/low anchoring (George & Hwang 2004), disposition effect proxy (Shefrin & Statman 1985), attention spike (Barber & Odean 2008), lottery characteristics composite (Bali, Cakici & Whitelaw 2011). Must run AFTER institutional flow (requires `inst_flow_momentum`). | Same | OK |
| **Location** | `operator1/features/behavioral_signals.py` (129 lines) | | |

### C19. Complexity Signals -- `compute_complexity_signals()` (NEW -- 2026-05-01)

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache with `return_1d`, `close` | Same | OK |
| **Output** | cache + `sample_entropy_21d`, `perm_entropy_21d`, `lz_complexity`, `approx_entropy_price` | Same | OK |
| **Operation** | 4 information-theoretic complexity measures: sample entropy (Richman & Moorman 2000), permutation entropy (Bandt & Pompe 2002), Lempel-Ziv complexity (1976), approximate entropy on price (Pincus 1991). Inlined from `antropy`/`tsfresh` -- zero added dependencies. High complexity signals low predictability (conformal band widening). | Same | OK |
| **Location** | `operator1/features/complexity_signals.py` (256 lines) | | |

### C20. Feature Normalization -- `compute_feature_normalization()` (NEW -- 2026-05-01)

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache with `survival_regime` column (from hierarchy_weights) | Same | OK |
| **Output** | cache + ~35 columns: `{var}_zscore_63d`, `{var}_percentile_252d`, `{var}_change_21d` for 10 key variables + `{var}_regime_zscore` for 5 survival-critical variables | Same | OK |
| **Operation** | MUST run LAST in feature pipeline before temporal models. Rolling z-scores (63d), percentile ranks (252d), and level changes (21d) for 10 key variables. Regime-conditional expanding z-scores for 5 survival variables using per-regime mean/std. Enables "is this unusual FOR THIS REGIME?" detection. | Same | OK |
| **Location** | `operator1/features/feature_normalization.py` (135 lines) | | |

### C21. Geographic Supply Chain Risk -- `compute_geographic_metrics()` (NEW -- 2026-04-18)

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `geo_segments` dict, `subsidiaries` list (from GLEIF) | Same | OK |
| **Output** | cache + `geo_hhi`, `china_revenue_pct`, `supply_chain_geo_hhi`, `trade_policy_uncertainty`, `tariff_exposure_score` | Same | OK |
| **Operation** | Computes geographic concentration (Herfindahl from revenue geo segments), China revenue exposure, supply chain geographic spread, trade policy uncertainty proxy, tariff exposure scoring. Consumed by conformal (geo_hhi widens intervals) and MC (stress triggers). | Same | OK |
| **Location** | `operator1/features/product_metrics.py` (within `compute_geographic_metrics`) | | |

### C22. Operational Efficiency -- `compute_operational_efficiency()` (NEW -- 2026-05-01)

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache with financial statement columns | Same | OK |
| **Output** | cache + `inventory_turnover`, `receivables_turnover`, `payables_turnover`, `sga_efficiency`, `capex_intensity` | Same | OK |
| **Operation** | 5 operational efficiency metrics from financial statements. Inventory/receivables/payables turnover ratios, SGA efficiency (revenue/SGA), capex intensity (capex/revenue). Consumed by HF asset quality and vanity modules. | Same | OK |
| **Location** | `operator1/features/product_metrics.py` (within `compute_operational_efficiency`) | | |

---

## Phase D: Estimation Engine

### D1. Estimator -- `run_estimation()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache DataFrame, `imputer_method` string ("split", "bayesian_ridge", or "vae") | Same | OK |
| **Output** | Augmented cache with per-variable columns: `{var}_observed`, `{var}_estimated`, `{var}_final`, `{var}_source`, `{var}_confidence`, `{var}_missingness_type`, `{var}_estimation_method`, `{var}_sensitivity_lower/upper`; `EstimationCoverage` result | Same | OK |
| **Operation** | **Phase 1:** Deterministic accounting identity fill (total_assets = total_liabilities + total_equity, etc., 5 iterations max). **Phase 2:** Classify NaN as MAR or MNAR. **Phase 3a (MAR):** **miceforest LightGBM MICE** (preferred, non-linear) or sklearn BayesianRidge MICE (fallback) + Gaussian Process + Matrix Completion ensemble. **Phase 3b (MNAR):** Heckman Selection + Pattern-Mixture + GAIN ensemble. Observed values are NEVER overwritten. | Same -- all 3 phases implemented | **ENHANCED** |
| **Note** | PerformanceWarning during in-loop column insertion is now suppressed (P1 fix). DataFrame defragmented via `.copy()` before return. | FIXED | OK |

---

## Phase D-extra: Adaptive Parameter Calibration

Three modules that replace fixed constants across the pipeline with data-derived values. Wired in main.py Steps 5j, 5k, and 5k.2 -- after peer data is available but before temporal models consume parameters.

### Dx1. Adaptive Thresholds -- `compute_adaptive_thresholds()` (Tier 1)

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `cache`, `linked_caches` (peer data from Step 5f), `regime_detector` (from Step 5.5), `fh_composite_scores` | Same | OK |
| **Output** | `ThresholdSet` with calibrated survival thresholds, regime mixer thresholds, vanity thresholds, FH label breakpoints | Same | OK |
| **Location** | `operator1/analysis/adaptive_thresholds.py` (836 lines) | | |
| **Operation** | 5 methods: (A) **Peer Percentile** (Huber 1981) -- survival triggers at P10/P90 of sector peer distribution, MAD-based fallback for small groups. (D) **BOCPD Deterioration Tightening** (Adams & MacKay 2007) -- when own-history shows structural downward shift, thresholds tighten by 20%. (E) **Sector Z-Score** (Iglewicz & Hoaglin 1993) -- vanity metrics flagged at 2 modified-Z-scores from sector median. (H) **Jenks Natural Breaks** (Fisher 1958) -- FH composite labels from optimal class boundaries via DP. (J) **HMM Emission Crossover** (Rabiner 1989) -- regime mixer thresholds from HMM Gaussian crossover point. | Same | OK |
| **Downstream** | Consumed by `compute_company_survival_flag()` (recalibrated), `compute_survival_probability()` (recalibrated), `compute_hierarchy_weights()` (re-run), `run_monte_carlo()` (via `threshold_set_to_mc_dict()`), `compute_dual_regimes()` (via `threshold_set_to_regime_dict()`) | Same | OK |
| **Fallback** | All thresholds have textbook defaults; adapted only when sufficient peer data or HMM results are available. Absolute floors prevent over-adaptation. | Same | OK |

### Dx2. Adaptive Model Parameters -- Tier 2 constants

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `cache`, `regime_detector`, `enriched_timeline_result`, Cox/sigmoid series | Same | OK |
| **Output** | `AdaptiveModelParams` with: blend weights, risk multiplier, GK factor, transition halflife, MC params, participation rate, PID gains, contagion probs, train splits, confidence bounds | Same | OK |
| **Location** | `operator1/analysis/adaptive_model_params.py` (1,215 lines) | | |
| **Operation** | 10+ methods: (5) **Kish Effective Sample Size** (Kish 1965) -- true information content from interpolation weights. (6) **Inverse-Variance Blending** (Cochrane 1954) -- Cox/sigmoid blend from prediction variance. (7) **Lambda PID Tuning** (Dahlin 1968) -- PID gains from error ACF half-life. (8a) **Copula Tail Contagion** (Joe 2014) -- edge-specific contagion from tail dependence. (8b) **Amihud Participation Rate** (Amihud 2002) -- liquidation rate from illiquidity. (9a) **Regime Risk Multiplier** -- HMM volatility ratio. (9b) **Garman-Klass Factor** (1980) -- intraday low from OHLC volatility. (9c) **Transition Half-Life** -- from enriched timeline switch durations. (10) **Precision-Targeted MC** (Glasserman 2003) -- path count for target SE. Also includes Category A (train splits, confidence bounds, percentile scoring) and Category C (conflict scoring, OHLC noise, Hurst exponent, bootstrap spread). | Same | OK |
| **Downstream** | Consumed by `survival_probability` (re-blended), `run_monte_carlo()` (n_paths, is_tilt), `run_forward_pass()` (PID gains), graph_risk (contagion probs), ownership_contagion (participation rate) | Same | OK |

### Dx3. Adaptive Windows & Hyperparameters -- Tier 3 constants

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `filing_calendar_result.detected_frequency`, `cache`, Kish n_eff | Same | OK |
| **Output** | `AdaptiveTier3Params` with: filing-anchored windows, NN hyperparams, particle noise, pattern thresholds, stale threshold, entity scoring weights | Same | OK |
| **Location** | `operator1/analysis/adaptive_windows.py` (552 lines) | | |
| **Operation** | 7 methods: (11) **Filing-Frequency-Anchored Windows** (Nyquist-Shannon) -- all rolling windows are integer multiples of filing period (short=base/3, medium=base, long=2*base, trend=4*base). (12) **Scaling-Law NN Architecture** (Kaplan 2020) -- d_model/hidden_dim proportional to n_eff. (13) **Innovation-Based Particle Noise** (Mehra 1970) -- state/obs noise from difference series std. (14) **Distribution-Based Pattern Thresholds** (Bulkowski 2008) -- doji=P10, body=P50 of body/range ratio. (16) **Confidence Decay Half-Life** -- proportional to filing period. (18) **Filing-Frequency Staleness** -- 2x filing period. (19) **Market-Specific Entity Scoring** -- CJK markets get higher ticker weight, lower name weight. | Same | OK |
| **Downstream** | Windows consumed by derived_variables, forecasting, forward_pass, burnout. NN params consumed by transformer_forecaster. Pattern thresholds consumed by pattern_detector. Staleness consumed by filing_calendar. | Same | OK |

---

## Phase E: Enriched Survival Timeline

### E1. Early Regime Detection -- `run_early_regime_detection()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache with `return_1d` and `volatility_21d` | Same | OK |
| **Output** | cache + `regime_hmm`, `regime_gmm`, `regime_label`, `structural_break`, `breakpoint_method`, `regime_hmm_prob_*` columns; `early_regime_result` with `detector` object | Same | OK |
| **Operation** | 1. **HMM** (4-regime Gaussian on returns+volatility). 2. **GMM** (unsupervised clustering). 3. **PELT** (structural break detection). 4. **BCP** (Bayesian change point). 5. **NEW: ChangeFinder** online change point detection (real-time SDAR, no look-ahead). Each wrapped in try/except with graceful fallback. | Same | **ENHANCED** |

### E2. Enriched Survival Timeline -- `compute_enriched_survival_timeline()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `regime_labels`, `regime_confidence` | Same | OK |
| **Output** | `enriched_timeline_result` with `.timeline` DataFrame containing: `regime_state`, `survival_intensity`, `regime_confidence`, `regime_switch`, `regime_transition_prob`, `survival_mode`, `survival_mode_code`, `switch_point`, `days_in_mode`, `stability_score_21d`, `market_regime` | Same -- merged into cache via reindex | OK |
| **Operation** | 1. Base survival timeline (6-mode classification). 2. Merge with HMM regime labels. 3. Compute survival intensity (continuous 0-1 metric). 4. Add transition probabilities and switch detection. | Same | OK |

---

## Phase F: Temporal Modeling

### F1. Regime Detector -- `detect_regimes_and_breaks()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache | Same -- SKIP if early detection already ran in Step 5.5 | OK |
| **Output** | cache + regime columns, `regime_detector` object | Same | OK |
| **Operation** | Same as E1. Guarded: only runs if `regime_label` not already in cache. | Same | OK |

### F2. Dual Regime Mixer -- `compute_dual_regimes()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache (with `regime_label` or `regime_hmm` columns) | Same | OK |
| **Output** | `dual_regime_result` with `market_regime_labels`, `fund_regime_labels`, `blended_weights` | Same | OK |
| **Operation** | 1. Extract market regime from existing HMM columns. 2. Classify fundamental regime from financial ratios (healthy/stressed/distress). 3. Compute blended weights for soft switching. | Same | OK |

### F3. Granger Causality -- `compute_granger_causality()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `variables` list (up to 25 float columns with >50 non-NaN obs) | Same | OK |
| **Output** | `granger_result` with `causality_matrix`, `significant_pairs`, `retained_variables`, `pruned_variables`, `network_density` | Same | OK |
| **Operation** | **PCMCI via tigramite** (preferred, handles autocorrelation and confounders) or pairwise Granger F-tests (fallback). **NOTE (2026-04-19):** Granger-based feature pruning REMOVED -- replaced by Boruta + PIMP + mRMR 3-layer selection (see F7.5). Granger result kept for informational purposes (profile, report, synergies). **`compute_time_varying_granger()` for rolling-window temporal causal graph.** | Same | **ENHANCED** |
| **Downstream** | Informational only -- pruning now handled by Feature Selector (sub-stage 3.8) | Pruning removed (2026-04-19) | **CHANGED** |

### F4. Transfer Entropy -- `compute_transfer_entropy()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `variables` list (up to 20 float columns with >30 non-NaN obs) | Same | OK |
| **Output** | `transfer_entropy_result` with pairwise entropy scores | Same | OK |
| **Profile storage** | Should store full result via `_available_dict()` | Was storing only `{"available": True}` | FIXED |

### F5. Cycle Decomposition -- `run_cycle_decomposition()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `variable="close"` | Same | OK |
| **Output** | `cycle_result` with `dominant_cycles` list (period, amplitude, phase) | Same | OK |
| **Operation** | **EMD (CEEMDAN) via EMD-signal** (preferred, adaptive for non-stationary data) or FFT-based spectral analysis (fallback) to identify dominant periodicities | Same | **ENHANCED** |
| **Downstream** | Fed to `inject_cycle_phase_features()` (Synergy B) to add `cycle_phase_*` columns to cache | Same | OK |

### F6. Pattern Detector -- `detect_patterns()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache (needs `open`, `high`, `low`, `close`) | Same | OK |
| **Output** | `pattern_result` with detected candlestick patterns (doji, hammer, engulfing, etc.), **motifs** (recurring patterns via stumpy Matrix Profile), **discords** (anomalies) | Same | **ENHANCED** |
| **Downstream** | Fed to `compute_pattern_drift_adjustment()` (Synergy C) for OHLC predictor drift | Same | OK |

### F7. Pre-Forecasting Synergies -- `apply_pre_forecasting_synergies()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `cycle_result`, `granger_result`, `transfer_entropy_result`, `linked_caches`, `extra_variables`, `economic_plane` | Same | OK |
| **Output** | cache (+ synergy features), `_extra_vars` (updated), `_synergy_meta` dict | Same | OK |
| **Operation** | 1. Inject cycle phase features (Synergy B). 2. Build unified causal network from Granger + TE (Synergy D). 3. Compute peer-adjusted survival thresholds (Synergy G). 4. Apply plane-aware model weights. | Same | OK |

### F7.5. Feature Selection -- Boruta + PIMP + mRMR (NEW -- 2026-04-19)

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `extra_variables` list, `regime_labels` | Same | OK |
| **Output** | `FeatureSelectionResult` with `boruta_confirmed`, `boruta_tentative`, `regime_selected` (per-regime), `mrmr_selected`, `method_contributions`, `n_input`, `n_output` | Same | OK |
| **Operation** | 3-layer feature selection replacing Granger-based pruning: (1) **Boruta** (Kursa & Rudnicki 2010) -- shadow-feature importance test via random forest, identifies confirmed/tentative/rejected features. (2) **PIMP** (Altmann 2010) -- Permutation Importance with P-values, per-regime feature ranking. (3) **mRMR** (Peng, Long & Ding 2005) -- minimum Redundancy Maximum Relevance, selects complementary feature set. Union of all three methods retained. | Same | OK |
| **Location** | `operator1/models/feature_selector.py` (~432 lines) | | |
| **Profile** | Stored in `profile["feature_selection"]` | Same | OK |

### F8. Forecasting -- `run_forecasting()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `extra_variables` list | Same | OK |
| **Output** | cache + forecast columns, `ForecastResult` with `.forecasts` (per-var, per-horizon point forecasts), `.metrics` (per-model RMSE/MAE), `.model_used`, `.residuals` | `.residuals` was None (never populated) | FIXED |
| **Operation** | For each variable, try models in order: 1. Kalman (local-level state-space). 2. GARCH (conditional volatility). 3. VAR (multivariate, AR(1) fallback). 4. LSTM (PyTorch, GBM/LR fallback). 5. Tree ensemble (RF/GBM/XGB). 6. Baseline (last-value or EMA). First model that fits successfully wins. **NEW standalone functions**: `fit_ets()` via statsforecast ETS (replaced AutoARIMA, 10-50x faster) and `fit_dynamic_factor()` (multi-variable DFM). `fit_autoarima()` removed (2026-04-16). | Same | **ENHANCED** |

### F9. Forward Pass -- `run_forward_pass()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `hierarchy_weights`, `regime_labels`, `extra_variables` | Same | OK |
| **Output** | `ForwardPassResult` with `errors_by_tier`, `errors_by_regime`, `model_states`, `predictions_log`, `total_days`, `pid_summary` | Same | OK |
| **Operation** | Day-by-day temporal walk: for each day t, predict t+1 using warmup models, compare to actual, update PID controller for adaptive learning rate adjustment. | Same | OK |

### F10. Walk-Forward -- `run_walk_forward()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `daily_cache`, `SurvivalTimelineResult` | Same (after fix) | FIXED |
| **Output** | `WalkForwardResult` with `day_errors`, `mode_scores`, `best_model_by_mode`, `retrain_dates`, `overall_best_model`, `overall_mae` | Was never called; `ForwardPassResult` was passed instead | FIXED |
| **Operation** | 1. Walk day-by-day using 4 model types (baseline, EMA, linear trend, mean reversion). 2. Track per-model per-survival-mode error. 3. Retrain at switch points. 4. Build mode-conditioned leaderboard. **NEW**: `aggregate_forward_pass_errors()` extracts per-model per-mode errors from forward pass. `compute_mode_confidence_sets()` via `arch.bootstrap.MCS` identifies statistically equivalent models per mode. | Was dead code -- now wired into pipeline | **ENHANCED** |

### F11. Burn-Out -- `run_burnout()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `hierarchy_weights`, `regime_labels`, `extra_variables` | Same | OK |
| **Output** | `BurnoutResult` with `iterations_completed`, `converged`, `best_rmse_by_tier` | Same | OK |
| **Profile storage** | Should appear in profile `extended_models` | Was not stored in profile | FIXED |
| **Operation** | Intensive re-training on recent data with convergence detection. Each iteration: reset to burnout_window, run forward pass with higher learning rates, measure accuracy, early-stop if no improvement. | Same | OK |

### F12. Monte Carlo -- `run_monte_carlo()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache (needs `return_1d`, `regime_label`) | Same | OK |
| **Output** | `MonteCarloResult` with `survival_probability` per horizon, `regime_distributions`, `transition_matrix`, `terminal_values` | Same | OK |
| **Operation** | 1. Estimate per-regime return distributions. 2. Build regime transition matrix. 3. Simulate 10,000 paths with regime switching. 4. Apply importance sampling for tail events. 5. Compute survival probability (fraction of paths not triggering survival thresholds). **NEW (2026-05-01):** Jump-diffusion model (Merton 1976) with Poisson jumps + antithetic variates for variance reduction. Jump parameters passed to importance sampling paths. **`run_multivariate_monte_carlo()`** jointly simulates (return, delta_current_ratio, delta_fcf_yield, delta_debt_to_equity) using copula correlation structure, checking survival triggers on simulated ratios directly. | Same | **ENHANCED** |

**Defects found in F12 during research (2026-12-09, all reproduced).** Full
rationale, industry sources and phased fix in
`plans/monte-carlo-industry-methods-adoption-plan.md`.

| ID | Defect | Evidence | Status |
|----|--------|----------|--------|
| D1 | **Importance weights overflow to `nan` when a jump coincides with a floored regime `std`.** The tilt alone is safe (max log-weight −283); adding the jump term against `std=1e-6` (sites 436, 1555) reaches log-weight **+5285**, so `exp` at line 1062 overflows → `inf` → `nan` survival probabilities. | Minimal repro: jump off → finite; jump on → `RuntimeWarning: overflow encountered in exp`. | **LIVE BUG** |
| D2 | The bootstrap CI resamples the *same* paths, so it cannot shrink with more computation; it is not a simulation error bar. QuantLib's `errorEstimate()=sqrt(variance/N)` is what an error bar looks like, and it is absent. | `bootstrap_survival_probability` draws only indices; consumed at `model_diagnostics.py:668`. | GAP |
| D3 | `effective_sample_size` (Kish) is computed and **never read** anywhere in `operator1/` — the exact warning that would catch D1. | grep across `operator1/` finds zero consumers. | GAP |
| D4 | `bootstrap_survival_probability:1115` computes `np.dot(weights, survival_flags)` as a bare expression and discards the point estimate. | Byte-verified dead expression. | MINOR |
| D5 | `run_multivariate_monte_carlo` is serial Python over `n_paths × horizon_steps`, with no error bar — same shape and same cost problem as `simulate_return_paths`. | Code read at line 1907; not covered by the Phase 4 vectorisation. | GAP |
| P | Serial sampler costs **103 s** per horizon at `n_paths=10_000`; a vectorised core costs **0.276 s** (**373x**, measured) and is distribution-equivalent (mean diff 1.3e-05, sd diff 2.1e-05, below 4.6e-05 seed noise). | Benchmarked locally; equivalence over 12 seeds. | MEASURED |

### F13. Copula -- `run_copula_analysis()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `variables` (auto-selected if None) | Same | OK |
| **Output** | `CopulaResult` with `copula_correlation`, `tail_dependence`, `joint_crisis_probability` | Same | OK |
| **Operation** | 1. Transform to uniform marginals (PIT). 2. Fit **Gaussian, Student-t, and Clayton copulas** (via `copulae` library). 3. **Select best by AIC**. 4. Estimate lower tail dependence from best-fitting copula. 5. Estimate joint crisis probability. | Same | **ENHANCED** |
| **Note** | Zero-variance columns now handled with noise injection (P2 fix) | FIXED | OK |

### F14. Transformer -- `train_transformer()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `variables` (up to 15 float columns with >100 non-NaN obs) | Same | OK |
| **Output** | `TransformerResult` with `forecasts`, `feature_importance`, `train_loss_history` | Same -- forecasts injected into `forecast_result` | OK |
| **Operation** | 1. Build sliding window sequences. 2. Train TemporalTransformer (multi-head self-attention + positional encoding). 3. Produce 1-step forecasts for each variable. | Same | OK |

### F15. Particle Filter -- `run_particle_filter()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `variables` (survival-related: cash_ratio, free_cash_flow_ttm, current_ratio, debt_to_equity) | Same | OK |
| **Output** | `ParticleFilterResult` with `filtered_states`, `particles_final`, `weights_final`, `percentiles` | Same | OK |
| **Operation** | Sequential Monte Carlo: maintain particle swarm, propagate via random walk, update weights via Gaussian likelihood, systematic resample when ESS drops. | Same | OK |

### F16. Conformal Prediction -- `build_conformal_result()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `ConformalCalibrator` (fed with residuals), `forecasts` dict, `horizons` dict | Calibrator was getting no residuals (always empty) | FIXED |
| **Output** | `ConformalResult` with distribution-free prediction intervals per variable per horizon | Same | OK |
| **Operation** | 1. **ConformalPIDCalibrator** (preferred) with PID-controlled coverage (Angelopoulos 2023) + hierarchical Mondrian per-survival-mode partitioning, or standard ConformalCalibrator (fallback). 2. Computes conformal quantile at target coverage. 3. Applies PID-adaptive adjustment for non-stationarity. 4. Builds intervals: forecast +/- conformal quantile. | Same -- now receives residuals from ForecastResult | **ENHANCED** |

### F17. DTW Analogs -- `find_historical_analogs()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache | Same | OK |
| **Output** | `DTWAnalogResult` with historical pattern matches and empirical forecasts | Same | OK |
| **Operation** | 1. Extract recent window of close prices. 2. DTW distance search over historical windows **+ cross-company search using linked_caches** (peer analogs weighted 0.7x). 3. Rank analog matches. 4. Derive empirical forecast from what happened after each analog. | Same | **ENHANCED** |

### F18. Prediction Aggregator -- `run_prediction_aggregation()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `forecast_result`, `mc_result`, `conformal_result`, `dual_regime_result`, `copula_result`, `dtw_result`, `granger_result`, `shap_result`, `walk_forward_result` | `walk_forward_result` was receiving `ForwardPassResult` (wrong type) | FIXED |
| **Output** | `PredictionAggregatorResult` with `predictions` (per-var, per-horizon `HorizonPrediction`), `technical_alpha` mask, `metadata` | Same | OK |
| **Operation** | 1. Compute inverse-RMSE ensemble weights **or FixedShareForecaster weights filtered by Model Confidence Sets**. 2. Apply regime blending (soft switching from dual_regime_result). 3. Aggregate point forecasts. 4. Build uncertainty bands (ConformalPIDCalibrator with Mondrian preferred, RMSE fallback). 5. Widen bands using copula tail dependence. 6. Add DTW analog forecasts. 7. Propagate Granger/PCMCI causal adjustments. 8. Attach SHAP explanations. 9. Apply Technical Alpha mask (hide OHLC except Low). 10. Recency-weighted RMSE from walk-forward + MCS-filtered mode-conditioned weights. | Step 10 was dead (always NaN) -- now active | **ENHANCED** |

### F19. SHAP Explainability -- `compute_shap_explanations()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `predictions` dict, `tree_models` dict (fitted model objects), `predict_fns` dict | Same -- now extracts `predict_fns` from `forward_pass_result.model_states` | OK |
| **Output** | `SHAPResult` with per-variable feature importance, top drivers, narratives | Same | OK |
| **Operation** | 1. Try TreeExplainer with tree_models. 2. Fall back to KernelExplainer with predict_fns. | Same | OK |

### F20. Sobol Sensitivity -- `run_sensitivity_analysis()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `target_variable="return_1d"` | Same | OK |
| **Output** | `SobolResult` with first-order and total-order sensitivity indices | Same | OK |
| **Operation** | Sobol variance-based global sensitivity analysis using Saltelli sampling | Same | OK |

### F21. Genetic Optimizer -- `run_genetic_optimization()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `forecast_result` | Same | OK |
| **Output** | `GAResult` with `best_weights`, `tier_weights`, `fitness_history`, `converged` | Same | OK |
| **Operation** | **Optuna TPE** tried first (faster convergence). Fallback: 1. Initialize population via Dirichlet distribution. 2. Evaluate fitness as -RMSE of weighted ensemble. 3. Tournament selection, crossover, mutation. 4. Elite carryover. 5. Converge after N generations. **NEW**: per-regime GA weight optimization. | Same | **ENHANCED** |

### F22. OHLC Predictor -- `predict_ohlc_series()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `forecast_result`, `mc_result`, `pattern_drift_multiplier` | Same | OK |
| **Output** | `OHLCResult` with next-day OHLC predictions | Same | OK |
| **Operation** | Combine forecast + Monte Carlo + pattern drift to predict next-day Open, High, Low, Close | Same | OK |

### F22.5. Recursive Day-by-Day Predictions -- `run_recursive_aggregation()` (NEW -- 2026-04-24)

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `forecast_result`, `mc_result`, `pred_result`, `regime_labels`, `conformal_result` | Same | OK |
| **Output** | `RecursiveResult` with per-day predictions for next 5-21 trading days, each day using the previous day's predicted values as inputs (autoregressive chaining) | Same | OK |
| **Operation** | Day-by-day recursive prediction: predict day t+1, inject predicted values as "actuals" for day t+2 prediction, repeat. Handles uncertainty propagation (bands widen each step). Stores per-step model weights, confidence decay, and regime transition tracking. | Same | OK |
| **Location** | `operator1/models/recursive_aggregator.py` | | |
| **Profile** | Stored in `profile["extended_models"]["recursive_predictions"]` via `result.to_dict()` | Same | OK |

### F23. Regime Shift Predictor -- `predict_regime_shifts()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `transition_matrix` (from MC), `regime_order`, `stability_score`, `transition_halflife` (from adaptive params), `reference_date` | Same | OK |
| **Output** | `RegimeShiftResult` with `prob_exit_21d`, `prob_exit_252d`, `expected_days_to_shift`, `most_probable_next_regime`, `current_regime`, `transition_matrix_used` | Same | OK |
| **Location** | `operator1/models/regime_shift_predictor.py` (351 lines) | | |
| **Operation** | Uses HMM transition matrix from Monte Carlo to predict when the current regime is likely to change and to which regime. Computes geometric CDF of regime exit. Adjusts by stability_score and transition_halflife from adaptive params. | Same | OK |
| **Profile** | Stored in `profile["predicted_regime_shifts"]` via `result.to_dict()` | Same | OK |

### F24. Model Diagnostics -- `compute_model_diagnostics()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache, `forecast_result`, `mc_result`, `copula_result`, `granger_result`, `cycle_result`, `dtw_result`, `conformal_result` | Same | OK |
| **Output** | `ModelDiagnosticsResult` with `n_models_assessed`, `n_models_on_track`, `overall_robustness`, per-model `expected_path` vs `actual_path` comparison | Same | OK |
| **Location** | `operator1/monitoring/model_diagnostics.py` (935 lines) | | |
| **Operation** | For each of 10 models (Kalman, GARCH, VAR, LSTM, Tree, MC, Copula, Granger, Cycle, DTW, Conformal), pre-computes what it SHOULD produce based on data characteristics, then compares against what it actually produced. Produces per-model robustness ratings (on_track/degraded/failed). | Same | OK |
| **Profile** | Stored in `profile["model_diagnostics"]` via `result.to_dict()` | Same | OK |
| **Report** | Rendered in sections 19.95-19.98 (Unified Survival System + Scenario Analysis + Model Diagnostics) in Premium tier | Same | OK |

---

## Phase F-extra: Modules Called Indirectly

### Fx1. PID Controller -- `compute_pid_adjustment()` (called inside forward pass)

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | Per-tier prediction error history | Same -- receives errors from forward pass loop | OK |
| **Output** | Adaptive learning rate multiplier per tier | Same | OK |
| **Operation** | PID (Proportional-Integral-Derivative) control loop that adjusts model learning rates based on prediction error trends. Prevents overshoot and oscillation during the forward pass. | Same | OK |

### Fx2. Macro Alignment -- `align_yearly_series_to_daily()` (called inside macro_quadrant)

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | Yearly or quarterly macro Series, daily DatetimeIndex | Same -- called from macro_quadrant.py | OK |
| **Output** | Daily-frequency Series with forward-filled macro values | Same | OK |
| **Operation** | Reindex a low-frequency macro series onto a daily business day index using forward-fill. Handles timezone and frequency mismatches. | Same | OK |

### Fx3. Ethical Filters -- `compute_all_ethical_filters()` (called inside profile_builder)

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache DataFrame | Same -- called from profile_builder.py line 762 | OK |
| **Output** | Ethical filter results: manipulation signals, quality flags | Same | OK |
| **Operation** | Scan financial data for signs of earnings manipulation, aggressive accounting, or data quality red flags. Complements Beneish M-Score from financial_health. | Same | OK |

---

## Phase F-extra-2: Geopolitical Risk Assessment

### Fx4. Conflict Risk Assessment -- `assess_conflict_risk()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `country_iso2` (ISO-2 code from VerifiedTarget), optional `company_name` | Same | OK |
| **Output** | `ConflictRiskResult` with `country_conflict_flag`, `company_conflict_flag`, `conflict_intensity_score` (0-1), `sanctions_flag`, `fragile_state_flag`, `conflict_type`, `recent_events_30d/90d`, `recent_fatalities_30d`, `conflict_trend`, `news_conflict_mentions_7d`, `news_conflict_tone`, `data_sources_used`, `confidence` | Same | OK |
| **Operation** | 1. Check static lists (World Bank FCS: 31 countries, OFAC/EU sanctions: 13 countries, active wars: 9 countries). 2. Fetch UCDP GED events (free, no key -- currently returns 401, falls back gracefully). 3. Query GDELT news (free, no key, 5s rate limiting). 4. Compute weighted intensity score (40% events + 20% fatalities + 25% flags + 15% news). 5. Set country/company conflict flags. | Same | OK |
| **Location** | `operator1/features/conflict_risk.py` | | |
| **Data sources** | UCDP GED API (auth required since 2025), GDELT (rate-limited), static lists (always available) | | |

### Fx5. Linked Entity Conflict Propagation -- `assess_linked_entity_conflict()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `linked_entities` dict from entity discovery (`{group_name: [entity_dict, ...]}`), `target_conflict` (ConflictRiskResult) | Same | OK |
| **Output** | Dict with `supply_chain_risk_score` (0-1), `revenue_exposure_score` (0-1), `competitive_advantage_score` (0-1), `linked_entities_in_conflict` (list), `linked_conflict_summary` (str) | Same | OK |
| **Operation** | For each linked entity group: check entity country against static conflict lists. Supplier/logistics in war zone -> supply chain risk. Customer in conflict -> revenue risk. Competitor in conflict -> competitive advantage. Financial institution -> credit risk (0.5x weight). Max severity per category. | Same | OK |
| **Location** | `operator1/features/conflict_risk.py` | | |

### Fx6. Conflict Risk Cache Injection -- `inject_conflict_risk_into_cache()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `cache` DataFrame, `ConflictRiskResult`, optional `linked_conflict` dict | Same | OK |
| **Output** | cache + columns: `country_conflict_flag`, `company_conflict_flag`, `conflict_intensity_score`, `sanctions_flag`, `fragile_state_flag`, `conflict_type`. Optional: `supply_chain_risk_score`, `revenue_exposure_score`, `competitive_advantage_score` | Same | OK |
| **Operation** | Set daily columns from conflict assessment result. All values are constant across the daily index (conflict status doesn't change day-to-day within a pipeline run). | Same | OK |
| **Downstream** | Consumed by `compute_company_survival_flag()` in `survival_mode.py` (conflict flag + sanctions flag are new survival triggers). Consumed by `_build_conflict_risk_profile_section()` in `profile_builder.py`. | Same | OK |

### Fx6b. Supply Chain Stress -- `compute_supply_chain_stress()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `conflict_result`, `linked_caches`, `relationships` | Same | OK |
| **Output** | Dict with `supply_chain_stress_flag`, `supply_chain_stress_score` (0-1), `stress_sources` list | Same | OK |
| **Operation** | Combines geopolitical risk + supplier financial health into one unified supply chain stress signal. Injected into cache as `supply_chain_stress_flag` and `supply_chain_stress_score`. | Same | OK |
| **Profile** | Stored in `profile["supply_chain_stress"]` | Same | OK |

### Fx6c. Predicted Next Filing Date -- `predict_next_filing_date()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `filing_calendar_result`, `reference_date` | Same | OK |
| **Output** | Dict with `predicted_date`, `confidence`, `method` | Same | OK |
| **Location** | `operator1/features/filing_calendar.py` | | |
| **Operation** | Extrapolates next expected filing date from detected filing frequency and last filing date. Uses median inter-filing gap + market-specific calendar adjustments. | Same | OK |
| **Profile** | Stored in `profile["filing_calendar"]["next_expected_filing"]` | Same | OK |

### Fx6d. Predicted OHLC Patterns -- `detect_patterns_on_predicted_ohlc()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `ohlc_result` (predicted candles from OHLC predictor), `last_candle` (latest actual) | Same | OK |
| **Output** | List of pattern dicts with `pattern_name`, `date`, `confidence` for next week's predicted candles | Same | OK |
| **Location** | `operator1/models/pattern_detector.py` | | |
| **Operation** | Runs candlestick pattern detection on the predicted OHLC series (from OHLC predictor). Detects doji, hammer, engulfing, etc. on forward-looking candles. Results stored in `pattern_result.predicted_patterns_week`. | Same | OK |
| **Profile** | Stored in `profile["extended_models"]["candlestick_patterns"]` via `_available_dict()` | Same | OK |

---

## Phase F-extra-3: Filing Discovery for Tier 2 Markets

### Fx7. BSE India Filing Discoverer -- `BSEFilingDiscoverer.discover_filings()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | BSE scrip code (e.g. `500325`), `years` lookback | Same | OK |
| **Output** | `FilingDiscovery` with list of `FilingMetadata` objects (title, filing_date, report_date, document_url, filing_type) | Same | OK |
| **Operation** | Query `api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w` with `strCat=Result`. Parse subject lines for fiscal period dates. Classify as annual/quarterly/interim. Construct PDF URLs from attachment UUIDs. | Same | OK |
| **Location** | `operator1/clients/filing_discoverer.py` | | |
| **Rate limit** | No documented limit; Referer header required | | |

### Fx8. BSE Filing PDF Download -- `BSEFilingDiscoverer.download_filing()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `FilingMetadata` with `document_url` | Same | OK |
| **Output** | Raw PDF bytes (validated: first 4 bytes must be `%PDF`) | Same | OK |
| **Operation** | HTTP GET to `bseindia.com/xml-data/corpfiling/AttachLive/{uuid}.pdf`. Validates PDF magic bytes. Rejects non-PDF content. | Same -- tested with Reliance 4.7MB PDF | OK |

### Fx9. ASX Filing Discoverer -- `ASXFilingDiscoverer.discover_filings()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | ASX ticker (e.g. `BHP`), `years` lookback | Same | OK |
| **Output** | `FilingDiscovery` with announcement metadata (headline, date, documentKey, filing_type) | Same | OK |
| **Operation** | Query `asx.api.markitdigital.com/asx-research/1.0/companies/{ticker}/announcements`. Filter by announcement type (PERIODIC REPORTS, ANNUAL REPORT) or headline keywords. | Same | OK |
| **Note** | Document download returns 404 for the MarkitDigital endpoint. Discovery-only for now. | Same | OK |

### Fx10. Filing Extraction Pipeline -- `try_filing_extraction()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `ticker`, `market_id`, `statement_type` (income/balance/cashflow), optional `llm_client` | Same | OK |
| **Output** | Canonical long-format DataFrame (columns: canonical_name, value, report_date, filing_date) filtered to the requested statement type | Same | OK |
| **Operation** | 1. Check per-ticker extraction cache (avoids redundant calls). 2. Get discoverer from registry. 3. Discover filings. 4. Download PDFs. 5. Extract via LLMFilingExtractor. 6. Cache combined result. 7. Filter by statement_type using canonical field name sets. | Same | OK |
| **Caching** | Module-level `_extraction_cache` keyed by `market_id:ticker`. First call does full pipeline; subsequent calls (income/balance/cashflow) return cached+filtered result. | Same | OK |
| **Location** | `operator1/clients/filing_discoverer.py` | | |
| **Wired in** | `operator1/clients/in_bse.py` -- tried before yfinance fallback in `_fetch_financials()` | Same | OK |

---

## Unwired Modules -- Investigation Results

### W6: `vanity.py` -- WIRED

**Status:** FIXED
**Location:** `operator1/analysis/vanity.py` (649 lines)
**Tests:** `tests/test_vanity_v2.py` (dedicated), referenced in `test_phase4_analysis.py`, `test_phase7_report.py`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache with derived vars, fh_* scores, sentiment (optional), peer_ranking (optional) | Same -- wired in main.py Step 5d after financial health | OK |
| **Output** | cache + `vanity_score`, `vanity_label`, `vanity_trend`, 5 component columns | Same | OK |
| **Operation** | 5-component composite: R&D mismatch, SGA bloat, capital misallocation, competitive decay, sentiment gap | Same | OK |

### W7: `supplement.py` -- WIRED

**Status:** FIXED
**Location:** `operator1/clients/supplement.py` (555 lines)
**Tests:** `tests/test_supplement_and_translator.py`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `profile` dict, `ticker`, `market_id` | Same -- wired in main.py after Step 2 profile fetch | OK |
| **Output** | Enriched profile with sector, industry, identifiers filled from OpenFIGI/regional APIs | Same | OK |
| **Operation** | OpenFIGI lookup + per-region enrichers (Euronext, JPX, TWSE, B3, Santiago) | Same | OK |

### Genuinely Unwired (Planned Features / Legacy)

| Module | Location | Lines | Tests | Status | Assessment |
|--------|----------|-------|-------|--------|------------|
| `portfolio_analysis.py` | `features/` | 283 | None | **Removed** | Intentionally deleted. User portfolio context is out of scope (Operator 1 analyzes companies, not portfolios). Institutional overlap (Part 2) blocked on data -- free PIT APIs don't provide 13F/holder data. |
| `llm_filing_extractor.py` | `clients/` | 571 | Used in `live_helpers.py` + `filing_discoverer.py` | **Wired** | Now integrated via `try_filing_extraction()` in `filing_discoverer.py`. BSE India discoverer downloads PDFs and feeds them to `extract_from_pdf()`. ASX discoverer provides announcement metadata (PDF download TBD). |
| `data_extraction.py` | `steps/` | 392 | Referenced by `cache_builder.py` for types | Not wired | **Legacy code.** Superseded by `main.py` inline extraction logic. Only used for `EntityData` type import by `cache_builder.py`. |
| `verify_identifiers.py` | `steps/` | 129 | None direct | Not wired | **Legacy code.** Superseded by `main.py` inline verification. Only imported by `data_extraction.py` for `VerifiedTarget` type. |

---

## Phase G: Profile Building

### G1. Profile Builder -- `build_company_profile()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `target_profile`, cache, `linked_aggregates`, all model results (regime, forecast, MC, prediction, estimation, graph_risk, game_theory, fuzzy, financial_health, sentiment, peer_ranking, macro_quadrant) | Same -- now also includes burnout_result, transfer_entropy_result, and conflict_risk | OK |
| **Output** | `profile` dict with all sections: identity, financials, survival, models, extended_models, conflict_risk, meta | Same -- `conflict_risk` section added via `_build_conflict_risk_profile_section(cache)` | OK |
| **Operation** | Assemble all model outputs into a single JSON-serializable profile dict. Conflict risk is built from cache columns: `country_conflict_flag`, `conflict_intensity_score`, `sanctions_flag`, `fragile_state_flag`, `conflict_type`, plus optional linked entity scores. | Same | OK |

---

## Phase I-extra: Run Provenance and Artifact Trust (NEW -- 2026-12-09)

Adopted from Qlib's `MLflowRecorder.start_run()` and `RestrictedUnpickler`.
Full rationale in `plans/qlib-institutional-rigor-adoption-plan.md`.

### I-P1. Run provenance -- `operator1/monitoring/provenance.py`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | nothing (reads `git`, `sys.argv`, `os.environ`, `platform`) | Same | OK |
| **Output** | one JSONL line: commit, branch, dirty flag, changed-file list, diff **sha256** + byte count, redacted argv, allowlisted env subset, package versions | Same -- `cache/<run>/run_provenance.jsonl` | OK |
| **Operation** | Called once from `main.py`, unconditionally, before the `--skip-models` branch. Every field captured inside its own guard; `capture()` never raises. | Same | OK |
| **Why** | On 2026-12-07 the PIT fix had been implemented, shipped and lost; it was recovered only by diffing the Kaggle bundle. Nothing recorded what code produced a run. | Record now exists | OK |
| **Secret rule** | `env_subset` is an **allowlist** (a denylist fails when `FOO_KEY_V2` appears). `argv` redacts the value after any `(?i)(key|token|secret|password|credential)` flag and any bare 32+ char credential-shaped token. | Verified: both probes absent from the written file | OK |

### I-P2. Restricted unpickling -- `operator1/safe_pickle.py`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | a `.pkl` under the run directory | Same | OK |
| **Output** | the object, or `RestrictedUnpicklingError` naming the refused global | Same | OK |
| **Allowlist** | measured, not guessed: shipped `*_result.pkl` reference 2 globals; a `state_*.pkl` with a real `ResampledCache` references 11 | Module prefixes: `operator1`, `pandas`, `numpy`, `builtins`, `collections`, `datetime`, `pathlib`, `enum`, `decimal`, `uuid`, `scipy`, `sklearn`, `statsmodels`, `torch` (as strings, so absent libraries do not break import) | OK |
| **Escape hatch** | `OP1_UNSAFE_PICKLE=1` or `load_trusted()`, each warning | Same | OK |
| **Callers** | `pipeline_state.py`: `_load_state`, `load_mf_result`, `load_mf_context` | Converted | OK |
| **Deliberately not converted** | `run_full_backtest_part{1..4}.py`, `run_lean_backtest.py` | Standalone dev scripts; load only their own files; already `try/except`-guarded | Decision recorded |

### I-P3. Named segments -- `Segments` in `walk_forward.py`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Shape** | Qlib's `{"train": ..., "valid": ...}` idea | `Segments(train_start, min_history, valid)` frozen dataclass | OK |
| **Guarantee** | a training window may never include a day after the one being predicted | `train_slice()` stops at `at` inclusive; enforced at the retrain site | OK |
| **Compatibility** | omitting it reproduces previous behaviour exactly | default `None`; a test asserts identical day/prediction counts | OK |

### I-P4. Log filtering -- `suppress()` in `logging_setup.py`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Shape** | Qlib's `LogFilter` | `@contextmanager` installing a regex filter on the target logger + console handlers | OK |
| **Restores** | filters removed on exit, including on exception | `finally` with `contextlib.suppress` | OK |

---

## Phase H: Report Generation

### H1. Report Generator -- `generate_all_reports()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `profile` dict, `gemini_client` (LLM), cache, `output_dir` | Same | OK |
| **Output** | Basic + Pro + Premium markdown reports, optional PDF, embedded chart images | Same | OK |
| **Operation** | 1. Extract key metrics from profile. 2. Generate narrative via LLM (or template fallback). 3. Generate charts (now for Pro + Premium tiers). 4. Embed chart `![](charts/filename.png)` references into markdown. 5. Three tiers with increasing detail. 6. New section 19.5: Geopolitical & Conflict Risk (Pro + Premium). 7. New Chart 9: Conflict Risk Dashboard (intensity gauge + status indicators). | Same | OK |
| **Chart embedding** | `_embed_charts_in_markdown()` maps 9 chart filenames to section headings and inserts image tags after matching headings. Charts generated for Pro and Premium tiers (was Premium-only). | Same | OK |
| **Section 19.5** | `_build_geopolitical_risk_section(profile)` renders status badge (CRITICAL/ELEVATED/MODERATE/LOW), risk factor table, UCDP event counts, GDELT news tone, linked entity conflict exposure table, investment implications narrative. Included in `TIER_SECTIONS` for Pro (section 195) and Premium. | Same | OK |

---

## Phase I: Staged Pipeline Architecture (NEW -- 2026-04-16)

### I1. Pipeline State -- `PipelineState`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | All local variables from main.py's `main()` function | Same | OK |
| **Output** | Serializable state bag: `cache.parquet` + `state_{sub_stage}.pkl` per checkpoint | Same | OK |
| **Location** | `operator1/pipeline_state.py` (567 lines) | | |
| **Operation** | Replaces hundreds of local variables in main.py. Each sub-stage reads/writes to PipelineState. Between sub-stages, state serializes to disk (Parquet for DataFrames, pickle for model results) so execution can resume in a fresh process. Supports linked_caches, linked_agg_df, raw statement DFs, and multi-frequency sub-directory helpers. | Same | OK |

### I2. Stage Runner -- `run_stages()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | `PipelineState`, `stage_spec` string (e.g. "3", "4.1", "3-6", "all") | Same | OK |
| **Output** | Mutated PipelineState with all sub-stage results populated + disk checkpoints | Same | OK |
| **Location** | `operator1/stages/runner.py` (436 lines) | | |
| **Operation** | Dispatches sub-stages with checkpoint save/resume. Parses stage specs, filters registry, loads from previous checkpoint if resuming. Each sub-stage wrapped in try/except with failed checkpoint save. | Same | OK |

### I3. Sub-Stage Modules (5 files, ~1,360 lines total)

| Sub-Stage | ID | Module | Models |
|-----------|----|----|--------|
| Regime Detection | 3.1 | `stage3_temporal.py` | HMM, GMM, PELT, BCP, ChangeFinder |
| Dual Regimes | 3.2 | `stage3_temporal.py` | Regime mixer |
| Granger Causality | 3.3 | `stage3_temporal.py` | PCMCI / Granger F-tests |
| Transfer Entropy | 3.4 | `stage3_temporal.py` | Shannon entropy |
| Cycle Decomposition | 3.5 | `stage3_temporal.py` | CEEMDAN / FFT |
| Pattern Detection | 3.6 | `stage3_temporal.py` | Candlestick + Matrix Profile |
| Pre-Forecast Synergies | 3.7 | `stage3_temporal.py` | Economic planes + causal pruning |
| Feature Selection | 3.8 | `stage3_temporal.py` | Boruta + PIMP + mRMR 3-layer selection |
| Forecasting | 4.1 | `stage4_forecasting.py` | Kalman, GARCH, VAR, LSTM, Tree, ETS |
| Forward Pass | 5.1 | `stage5_forward.py` | PID-controlled walk |
| Burn-Out | 5.2 | `stage5_forward.py` | Exponential gradient calibration |
| Walk-Forward | 5.3 | `stage5_forward.py` | MCS + FixedShare |
| Monte Carlo | 5.4 | `stage5_forward.py` | Regime-switching MC |
| Copula | 5.5 | `stage5_forward.py` | Gaussian/Student-t/Clayton |
| Regime Shift Prediction | 5.6 | `stage5_forward.py` | HMM transition CDF |
| Transformer | 6.1 | `stage6_ensemble.py` | Multi-head attention |
| Particle Filter | 6.2 | `stage6_ensemble.py` | Sequential MC |
| Conformal Prediction | 6.3 | `stage6_ensemble.py` | PID calibrator + Mondrian |
| DTW Analogs | 6.4 | `stage6_ensemble.py` | Dynamic Time Warping |
| Prediction Aggregation | 6.5 | `stage6_ensemble.py` | Inverse-RMSE + FixedShare |
| SHAP | 6.6 | `stage6_ensemble.py` | TreeExplainer / KernelExplainer |
| Sobol | 6.7 | `stage6_ensemble.py` | Saltelli sensitivity |
| TV Granger | 6.8 | `stage6_ensemble.py` | Rolling-window causal |
| MV Monte Carlo | 6.9 | `stage6_ensemble.py` | Copula joint simulation |
| Genetic Optimizer | 6.10 | `stage6_ensemble.py` | Optuna TPE / GA |
| OHLC Predictor | 6.10 | `stage6_ensemble.py` | Forecast + MC + pattern drift |
| Recursive Predictions | 6.11 | `stage6_ensemble.py` | Day-by-day autoregressive chaining |
| USS + Scenario | 7.1 | `stage7_integration.py` | Forecast bounding + 3-scenario MC |
| Retro Calibration | 7.2 | `stage7_integration.py` | Empirical Bayes |
| Model Diagnostics | 7.3 | `stage7_integration.py` | Expected vs actual path |
| Multi-Frequency | 7.4 | `stage7_integration.py` | 5-frequency pipeline + fusion |
| Hedge Fund | 7.5 | `stage7_integration.py` | 15 metrics + scorecard |

---

## Phase J: Product Segment Extraction (NEW -- 2026-04-11 to 2026-04-14)

### J1. Product Segment Extraction -- `extract_segment_data()` (per-market)

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | Company identifier (ticker/CIK) | Same | OK |
| **Output** | Dict with `segments` (name -> revenue), `descriptions` (name -> text), `n_segments`, `has_revenue`, `has_descriptions`, `source` | Same | OK |
| **Operation** | Per-market segment extraction using native XBRL, 10-K text, akshare, IRBank, or PDF parsing. Results injected into cache via `product_metrics.py`. | Same | OK |
| **Wired in** | `main.py` Step 5i.6 (before temporal models) | | |

**Market coverage (15 markets with segment extraction):**

| Market | Method | Source |
|--------|--------|--------|
| US SEC EDGAR | XBRL OperatingSegmentsMember + 10-K text fallback | edgartools |
| EU ESEF | XBRL dimensional facts (IFRS 8) | filings.xbrl.org |
| UK Companies House | ESEF crossover + PDF fallback + docTR OCR | iXBRL + camelot |
| KR DART | XBRL segment extraction | dart-fss |
| JP J-Quants | IRBank (primary) + SEC EDGAR 20-F ADR (fallback) | IRBank scraper |
| CN SSE | akshare/EastMoney stock_zygc_em | akshare |
| TW MOPS | doc.twse.com.tw PDF (primary) + SEC EDGAR ADR (fallback) | pdfplumber |
| CL CMF | SEC EDGAR ADR | edgartools |
| BR CVM | DFP PDF + fuzzy parser | pdfplumber + camelot |
| SA Tadawul | XBRL + enhanced PDF keywords | curl_cffi |
| CH SIX | 3 paths (ESEF crossover, dividend, LLM) | SIX APIs |
| ZA JSE | SENS PDF + SA number format | pdfplumber |
| MX BMV | XBRL IFRS 8 Operating Segments | BMV XBRL JSON |
| NL/ES/IT/SE | ESEF XBRL dimensional facts (IFRS 8) | filings.xbrl.org |

### J2. Product Metrics -- `compute_product_metrics()`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | cache DataFrame, segment data dict | Same | OK |
| **Output** | cache + `segment_hhi`, `cannibalization_rate`, `network_effect_score`, `input_cost_pressure`, `growth_runway_quarters`, `maturity_concentration`, `estimated_market_share`, `dominant_segment_growth`, `net_new_revenue_pct` | Same | OK |
| **Location** | `operator1/features/product_metrics.py` (579 lines, NEW) | | |
| **Operation** | Computes quantitative product metrics from segment revenue data. HHI measures concentration risk. Cannibalization rate detects revenue shifts between segments. Network effects scored from revenue acceleration patterns. | Same | OK |
| **Downstream** | Consumed by temporal models (via `_extra_vars`), Monte Carlo (`segment_hhi` for concentration risk flag), profile builder (`profile["product_segments"]`) | Same | OK |

---

## Phase K: OCR Pipeline for Image-Based PDFs (NEW -- 2026-04-13 to 2026-04-14)

### K1. docTR OCR Fallback

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | Image-based PDF bytes (scanned documents, UK Companies House) | Same | OK |
| **Output** | Extracted text per page | Same | OK |
| **Operation** | Uses `python-doctr` deep learning OCR (Mindee) for image-based PDF extraction when camelot/pdfplumber find no text. Batched processing (50 pages/batch) with disk caching for resume on timeout. `max_batches_per_run` limit for staged processing. | Same | OK |
| **Location** | `operator1/clients/fuzzy_pdf_parser.py` (OCR integration), `scripts/run_ocr_batch.py`, `scripts/check_ocr_cache.py` | | |
| **Dependencies** | `python-doctr>=1.0` (optional, graceful fallback) | | |

---

## Phase L: Advanced Hedge Fund Methods + Fusion (NEW -- 2026-04-03)

### L1. Advanced HF Methods -- `hedge_fund/advanced_methods.py`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | Raw statement DFs, cache, all upstream model results | Same | OK |
| **Output** | 15 additional investment-grade metrics (Piotroski F-Score, Ohlson-Udell, Altman Z''', forensic CF, Merton default, etc.) | Same | OK |
| **Location** | `operator1/hedge_fund/advanced_methods.py` (1,403 lines, NEW) | | |
| **Profile** | Stored in `profile["hedge_fund"]["advanced_methods"]` | Same | OK |

### L2. Cross-Pipeline Insight Fusion -- `hedge_fund/fusion.py`

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | HF results, multi-frequency results, signal IC, filing calendar, survival controller | Same | OK |
| **Output** | 8-method fused insights combining HF metrics with pipeline temporal/multi-freq results | Same | OK |
| **Location** | `operator1/hedge_fund/fusion.py` (818 lines, NEW) | | |
| **Operation** | Fuses: (1) signal quality from IC, (2) filing frequency alignment, (3) survival regime context, (4) multi-frequency trend consistency, (5) cross-method convergence scoring, (6) regime-conditional HF weighting, (7) temporal decay adjustment, (8) confidence calibration | Same | OK |

---

## Phase M: Full-Pipeline Per-Frequency Architecture (NEW -- 2026-04-16)

### M1. Per-Frequency Sub-Stages

| | Expected | Actual | Status |
|---|----------|--------|--------|
| **Input** | Daily cache, raw statement DFs | Same | OK |
| **Output** | Per-frequency pipeline results with post-fusion HF analysis | Same | OK |
| **Operation** | Multi-frequency pipeline refactored: each frequency runs as a sub-stage with checkpoint save/resume. Post-fusion HF runs once on fused results (not per-frequency). ResampledCache constructor now includes 3 previously missing fields for MF disk serialization. HF runs once in `mf.fuse`, Stage 3 skips if already available. | Same | OK |

---

## Summary of All Fixes Applied

| Issue | Location | What was wrong | What was fixed |
|-------|----------|----------------|----------------|
| W1 | main.py:1728 | `ForwardPassResult` passed as `walk_forward_result` | Now passes actual `WalkForwardResult` |
| W2 | main.py | `run_walk_forward()` never called | Now called after burn-out phase |
| W3 | forecasting.py | `ForecastResult.residuals` did not exist | Added field + populated from validation RMSE |
| W4 | main.py | `burnout_result` not in profile | Now stored in `extended_models` |
| W5 | main.py:1962 | `transfer_entropy_result` stored as `{"available": True}` | Now uses `_available_dict()` for full data |
| P1 | estimator.py:542 | PerformanceWarning from fragmented DataFrame | Warning suppressed; defragmentation already occurs via `.copy()` |
| P2 | copula.py:69-74 | NaN from `np.corrcoef` on zero-variance columns | Zero-variance guard + NaN fallback to identity |
| W6 | vanity.py | Profile builder expects vanity columns but `compute_vanity_scores()` never called | **FIXED** -- wired `compute_vanity_score(cache)` in main.py Step 5d after financial health |
| W7 | supplement.py | Profile enrichment for non-US markets never called | **FIXED** -- wired `enrich_profile()` in main.py after Step 2 profile fetch |
| W8 | main.py:1109 | `analyze_competitive_dynamics()` never receives `linked_caches` -- always returns "monopoly" with 0 competitors | **FIXED** -- now passes `competitor_caches=linked_caches` |
| W9 | main.py:1758 | `compute_shap_explanations()` never receives `tree_models` or `predict_fns` -- explanations always empty | **FIXED** -- now extracts `predict_fns` from `forward_pass_result.model_states` |
| P3 | derived_variables.py:662 | PerformanceWarning from 39 column-by-column insertions across compute stages | Added `result.copy()` defragmentation before return |
| S2 | genetic_optimizer.py:182 | GA uses EWM/shifted proxy predictions instead of actual per-model forecast arrays | **IMPROVED** -- GA now seeds half the population with inverse-RMSE-informed weights from `forecast_result.metrics`, giving the optimizer a head start from the real model performance |
| S14 | forecasting.py:1682 | Conformal calibrator receives synthetic `+/-RMSE` pairs (~12-14 points) instead of actual validation residuals (hundreds) | **FIXED** -- Added `test_residuals` field to `ModelMetrics`; Kalman, LSTM, tree, and baseline wrappers now store actual residuals; collection logic prefers real residuals with synthetic fallback |
| S15 | news_sentiment.py:1 | Docstring says "Fetches stock news from FMP (1 API call)" but FMP was removed. Actual source is GNews/RSS. `_fetch_news_alpha_vantage()` at line 190 is dead code (redirects to gnews). | **FIXED** -- docstring updated |
| S16 | constants.py:8-9 | `DATE_END = date.today()` and `DATE_START` computed at import time, not at call time. In a long-running process or multi-day library use, the date window is stale. | **FIXED** -- added `get_date_window()` function; module-level constants kept for backward compatibility |
| B3 | financial_health.py:379,383 | PE ratio capped at fixed 200, EV/EBITDA capped at fixed 100 regardless of sector/distribution | **FIXED** -- adaptive caps via 3-method consensus: Log-Normal P99.5 (Aitchison & Brown 1957), Tukey Extreme Fence (Tukey 1977), MAD-Based Cap (Iglewicz & Hoaglin 1993). Floor/ceiling bounds preserved. |
| R1 | report_generator.py:2214-2353 | 140 lines of unreachable dead code after `return` in `_build_economic_position()`, duplicating `_build_appendix()` methodology | **FIXED** -- dead code deleted, file reduced from 4151 to 4034 lines |
| R2 | report_generator.py:2932 | `_build_economic_position()` existed but was not wired in `_section_builders` -- economic plane data invisible in reports | **FIXED** -- added as section 75 ("Economic Position & Industry Classification") in PRO and PREMIUM tiers |
| R3 | report_generator.py:4049 | LLM validation logged "Attempting to append missing section" but never actually appended -- complete no-op | **FIXED** -- implemented auto-patching: missing sections now appended from fallback template builders with keyword matching |
| R4 | report_generator.py:1141,1159,1190 | Section 9 (Predictions) used wrong profile keys for conformal (`conformal_intervals` vs `extended_models.conformal_prediction`), SHAP, and DTW analogs -- all always empty | **FIXED** -- changed to read from `extended_models` sub-dict where data actually lives |
| R5 | report_generator.py:2577 | Stale `geopolitical_risk` fallback key never produced by any module | **FIXED** -- removed dead fallback |
| R6 | profile_builder.py:675 | `_build_historical_section()` crashes on `cache=None` (None guard placed after `.columns` access) | **FIXED** -- moved None guard before `.columns` access |
| R7 | test_phase7_report.py:222,679,708 | 17 tests failing due to obsolete `output_path` parameter and stale file existence assertions | **FIXED** -- removed `output_path`, updated assertions to test returned dict directly (34/34 pass) |
| S17 | forecasting.py | AutoARIMA via statsforecast is slow (30s+ per variable) and occasionally hangs | **FIXED (2026-04-16)** -- Replaced with statsforecast ETS (10-50x faster). `fit_autoarima()` removed. `fit_ets()` added as standalone function. 30s timeout added as safety net. |
| S18 | main.py / stages/ | No checkpoint save/resume; entire pipeline must re-run on failure | **FIXED (2026-04-16)** -- Added staged pipeline architecture. PipelineState serializes to disk (Parquet + pickle). 30 sub-stages across Stages 3-7 with per-model granularity. Resume via `--stage 4.1 --run-dir cache/AAPL`. |
| S19 | 15 wrappers | No product segment extraction capability | **FIXED (2026-04-11 to 2026-04-14)** -- Added `extract_segment_data()` to 15 market wrappers using native XBRL (IFRS 8), 10-K text parsing, akshare, IRBank, and PDF fallback. `product_metrics.py` (289 lines) computes segment_hhi, cannibalization_rate, network_effect_score. |
| S20 | fuzzy_pdf_parser.py | Image-based PDFs (scans) produce empty extraction | **FIXED (2026-04-13)** -- Added docTR OCR fallback for image-based PDFs. Batched processing (50 pages/batch) with disk caching for resume on timeout. |
| S21 | hedge_fund/engine.py | HF pipeline lacked advanced forensic methods | **FIXED (2026-04-03)** -- Added `advanced_methods.py` (911 lines, 15 methods including Piotroski F-Score, Altman Z''', forensic CF) and `fusion.py` (652 lines, 8-method cross-pipeline insight fusion). |
| S22 | multi_frequency_runner.py | MF pipeline ran sequentially in main.py, no sub-stage checkpoints | **FIXED (2026-04-16)** -- Split into per-frequency sub-stages with disk serialization. Post-fusion HF runs once (not per-frequency). ResampledCache constructor fixed with 3 missing fields. |
| S23 | backtest_runner.py | 13 parity bugs vs main.py (HMM look-ahead, missing kwargs, profile gaps) | **FIXED (2026-04-15)** -- HMM look-ahead bias fixed, missing kwargs added, profile gap fields populated. |
| S24 | scoring_weights.py | 7 analytical modules using hardcoded constants instead of config | **FIXED (2026-04-04)** -- Wired conflict_weights, vanity_weights, frequency_fusion, uss_model_switching, and others to `config/scoring_weights.yml`. |
| S25 | granger_causality.py | Granger-based feature pruning too aggressive, removes useful features | **FIXED (2026-04-19)** -- Replaced with Boruta + PIMP + mRMR 3-layer feature selection (sub-stage 3.8). Granger result kept for informational purposes. |
| S26 | monte_carlo.py | Geometric Brownian motion ignores fat-tail jumps | **FIXED (2026-05-01)** -- Added Merton jump-diffusion model with Poisson jumps + antithetic variates for variance reduction. Jump parameters passed to importance sampling paths. |
| S27 | us_edgar.py | Missing critical balance/income fields after edgartools XBRL extraction (SEC 429 rate limiting) | **FIXED (2026-04-19)** -- CompanyFacts API fallback fills missing fields from SEC `api/xbrl/companyfacts/CIK{cik}.json`. Auto-discovery of company-specific XBRL concepts via keyword matching. |
| S28 | prediction_aggregator.py | No recursive day-by-day predictions (only single-step forecasts) | **FIXED (2026-04-24)** -- Added `recursive_aggregator.py` (sub-stage 6.11) with autoregressive chaining for 5-21 day ahead predictions. |
| S29 | run_backtest_staged.py | No orchestrator for running 35+ sub-stages as separate processes | **FIXED (2026-04-30)** -- Added staged backtest compiler that runs each sub-stage via `subprocess.run()` with progress tracking, failure resume, and per-stage timing. |
| S30 | main.py / stages/ | Gap features (options, cross-asset, event calendar, geographic) not wired into MC/conformal/extra_vars | **FIXED (2026-04-18)** -- Options/cross-asset/event/geographic features wired into MC stress triggers, conformal interval widening, extra_vars list, and per-frequency MF state. |
| S31 | derived_variables.py | Only ~50 features, missing microstructure, stationarity, credit, tail risk, forensic signals | **FIXED (2026-05-01)** -- Expanded to 96 features across 24 computation stages. Added Corwin-Schultz spread, Kyle lambda, Hurst exponent, fractional differentiation, CCC, covenant proximity, skewness/kurtosis, forensic accounting signals. |
| S32 | survival_mode.py | No gradient early warning or uncertainty bands on survival probability | **FIXED (2026-05-01)** -- Added `compute_survival_velocity()` (Duffie et al. 2007) for deterioration rate tracking + `compute_survival_uncertainty()` bootstrap P10/P90 bands. |
| S33 | financial_health.py | No multi-model ensemble for distress prediction | **FIXED (2026-05-01)** -- Added `fh_ensemble_distress_prob` stacking Altman Z + Ohlson O + Zmijewski + Merton PD. Added CVaR-weighted composite (Rockafellar & Uryasev 2000). |
| S34 | report_generator.py | New L2/L4/L5 profile keys not rendered in reports | **FIXED (2026-05-01)** -- Added rendering for ensemble distress, CVaR composite, DuPont decomposition, Kelly sizing, cross-frequency momentum in report sections. |
| S35 | frequency_separator.py | Mixed Q+A filings merged naively, producing flow variable mismatches (annual totals in quarterly windows -> 319% gross margin) | **FIXED (2026-05-02)** -- Upgraded with Bayesian frequency detection, Chow-Lin temporal disaggregation, Denton proportional reconciliation. Revenue-ratio-scaled backfill from lower to higher frequencies. |
| S36 | llm_base.py | No system prompts for LLM calls -- report generation produces hype-laden language | **FIXED (2026-05-02)** -- Added `config/llm_system_prompts.yml` with anti-hype guardrails for entity discovery, report generation, and data extraction. |
| S37 | main.py / cache | `shares_outstanding` and `market_cap` missing from daily cache -- PE, EV, fcf_yield, and cash adequacy survival floor all NaN | **FIXED (2026-05-07)** -- Inject `shares_outstanding` from profile dict into cache. Compute `market_cap = close * shares_outstanding` when not already present. |
| S38 | derived_variables.py / financial_health.py | PE, EV/EBITDA, fcf_yield, P/S ratios computed on daily-interpolated flow data (grossly distorted) | **FIXED (2026-05-07)** -- Use filing-frequency values for cross-type ratios (market price / flow variable). Forward-fill from Q/A pipeline results into daily cache. |
| S39 | stages/ | No frequency-first pipeline -- temporal models run on daily cache with distorted Q/A ratios | **FIXED (2026-05-07)** -- Added frequency-first pipeline architecture (Stage 2). Each frequency (A/Q/S/M/W/D) runs its own derived_vars + survival + FH + regime + forecast + MC. Fusion forward-fills correct Q/A ratios into daily cache BEFORE temporal models (Stage 3+). |
| S40 | derived_variables.py / survival_mode.py / financial_health.py | Hardcoded 252 trading days per year in volatility annualization, Altman Z, runway computation | **FIXED (2026-05-07)** -- Added frequency-aware formulas. `freq_constants.py` provides `steps_per_year(freq)` returning 252/52/12/4/2/1. Volatility scales by `sqrt(steps_per_year)`. Altman Z components x3 (EBIT/TA) and x5 (Revenue/TA) are flow variables -- now use annualized values at Q/A/S frequencies. Liquidity runway uses frequency-appropriate monthly burn rate. |
| S41 | forecasting.py / conformal.py | Point forecasts with no distributional shape -- conformal bands are symmetric even when return distribution is skewed | **FIXED (2026-05-07)** -- Added 6 Beyond Bands distributional forecasting methods: (1) Distributional Random Forest, (2) Quantile Regression Forest, (3) Conformalized Quantile Regression, (4) NGBoost, (5) GAMLSS, (6) Bayesian Neural Network. `fit_distributional()` integrated into forecasting cascade. MC barriers passed through `run_simulation()` for barrier-aware path generation. Scenario decomposition rendering in report + dashboard. |
| S42 | conformal.py / prediction_aggregator.py | Confidence bands inverted (lower > upper) for some variables; bands too wide/narrow without regime context | **FIXED (2026-05-06)** -- 6 expert uncertainty improvements: (1) ConformalPIDCalibrator with online alpha tracking, (2) IV blend weight calibration from realized coverage, (3) width caps at 3x base width, (4) asymmetric widening from return skewness, (5) regime-conditional width scaling, (6) event proximity widening. |
| S43 | signal_ic.py | Signal IC computation takes 270 seconds (blocks pipeline) | **FIXED (2026-05-06)** -- Vectorized Spearman IC computation using `scipy.stats.spearmanr` on full matrix instead of per-variable loop. 270s -> 1s (287x speedup). |
| S44 | hedge_fund/engine.py + advanced_methods.py | HF pipeline has 15 base metrics but no forensic quality or market-data-driven signals | **FIXED (2026-05-06)** -- 30-method upgrade in 9 phases: (P1) Piotroski F-Score, balance sheet velocity, earnings persistence, forensic cashflow, OU mean reversion, accruals rank, Altman Z''. (P2) GARCH vol term structure, insider alignment, capital cycle, earnings torpedo, VRP proxy. (P3) Fama-French alpha stub, implied cost of capital, Merton default, cross-asset regime. Multi-frequency HF metrics for Momentum, DCF, Leverage Stress. HF data sufficiency validation to prevent misleading grades. |
| S45 | stage7_integration.py | HF sub-stage 7.5 is monolithic (all 30+ methods in one sub-stage, 180s timeout) | **FIXED (2026-05-06)** -- Split into 4 sub-stages: 7.5.1 (base metrics + scorecard + position), 7.5.2 (advanced methods), 7.5.3 (multi-freq HF variants), 7.5.4 (fusion). Each with independent timeout. |
| S46 | forecasting.py / monte_carlo.py / ohlc_predictor.py / financial_health.py | 4 cascading backtest bugs: (1) MC drawdown NaN from burn-out contamination, (2) OHLC year-end $78.89 crash, (3) FH=28.97 for Apple, (4) survival non-monotonic 1d=0%/21d=99.8% | **FIXED (2026-05-09)** -- (1) `get_regime_distributions()` filters to return-scale values only (`|v|<1.0`), MC rejects burn-out distributions with `|mean|>1.0` or `std>1.0`. (2) Noise growth changed from linear `0.02*day` to `sqrt(day)/12`, survival_mult clamped to [1.0,1.5]. (3) Sector-aware FH baseline floors for technology/financial/comms sectors, gated by gross margin + positive FCF. (4) `SECTOR_SURVIVAL_OVERRIDES` dict + `get_sector_aware_thresholds()` propagate sector thresholds to MC (technology: current_ratio<0.7 instead of <1.0). |
| S47 | stage5_forward.py / main.py | Sector-aware survival thresholds from `survival_mode.py` not propagated to MC simulation or FH scoring | **FIXED (2026-05-09)** -- MC `run_monte_carlo()` now receives sector via `get_sector_aware_thresholds()`. `compute_financial_health()` now accepts `sector` parameter for baseline floor adjustments. |
| S48 | various | Deep scan fixes (2026-05-03 to 2026-05-06): forward pass KeyError 0, CopulaResult attribute mismatches, 4 broken models for pickle serialization, conformal residuals attribute name, 9 missing profile defaults, balance field gaps, dead code removal, NameError bugs, SEC EDGAR rate limiting | **FIXED** -- 30+ individual bug fixes across 15+ files from 4 deep scan passes. |

---

# External research: how comparable projects obtain and organise this data

Researched 2026-12-07 from primary sources (library source, official docs), to
answer "is there a pattern, feature, algorithm or whole arrangement worth
copying". Four findings, ordered by how much they change what we do.

## F1 (actionable, highest value): our as-of join ignores knowledge time

The bitemporal pattern — every fact carries **event time** (the fiscal period)
and **knowledge time** (when it became knowable) — is standard practice for
point-in-time financial data. The invariant: *a query as-of K sees exactly the
rows whose knowledge time ≤ K*. Restatements and late filings then become visible
history rather than silent rewrites.

**We already hold both timestamps and use only one.** Measured:

- `us_edgar.get_income_statement` returns `filing_date` ("the SEC acceptance
  date") alongside `report_date` — verified in the client's own docstring and
  code.
- `canonical_translator` preserves both columns and even sorts by
  `filing_date` DESC to pick the latest filing per period.
- But `cache_builder._asof_merge_statement` joins on **`report_date` only**:

      pd.merge_asof(..., left_on="date", right_on="_report_date",
                    direction="backward")

So for each day t we attach the latest row whose *period* ended before t, not the
latest row a person *could have read* before t. A 10-K covering FY2023 filed in
February 2024 is attached from 2023-12-31, handing the model about two months of
future knowledge. That is textbook look-ahead bias — the exact failure the
bitemporal pattern exists to prevent — and it is in the feature-building path
every downstream model consumes.

Not yet quantified in days: the live client needs network, and the frozen AAPL
fixtures are absent (`tests/fixtures/` holds only `expected_ranges.yml`, so golden
data was never generated). Quantifying it is the first step of any fix, and needs
either network or generated fixtures.

**STATUS: FIXED (2026-12-07).** And the fix had already been written once —
this is a *recovered* defect, not a new one.

Diffing the local `cache_builder.py` against the copy shipped to Kaggle in the
archived bundle (`cache/kaggle/AbduK5_operator1-ca-sedar-aapl/.../cache_builder.py`)
showed the shipped file already contained the PIT alignment, in a later revision
than local. It had been implemented, shipped, and then lost when the local tree
diverged. Recovered from the archive and re-applied.

What was recovered:

- the merge key becomes `_public_date` = `filing_date` when usable, else
  `report_date`;
- the `report_date` fallback logs "This is NOT strict point-in-time -- expect
  look-ahead bias", so an unsafe run announces itself;
- `_validate_no_lookahead` takes `date_col` and checks `_merge_date`;
- `keep_cols` excludes every raw date column, so `report_date`/`filing_date`
  cannot leak into the daily frame behind the merge key.

Verified: a statement covering FY2023 and filed 2024-02-15 now attaches from
**2024-02-15** instead of 2024-01-01. The 45-day leak is gone. The fallback path
still attaches from the period end and warns.

Three tests pin it (`TestPointInTimeAlignment` in `tests/test_phase3_features.py`),
including one asserting no raw date column survives into the daily frame.

**Follow-up (2026-12): the recovered fix is now the only implementation.**
Recovering it fixed *one* of six copies of the merge. The full consolidation,
the removal of every mode switch, and the end-to-end proof are in section A2
above. The short version:

- `operator1/steps/pit_merge.py` is the single merge; six call sites delegate
  (`main.py` target + linked entities, `backtest_runner.py` target + linked
  entities, `cache_builder._asof_merge_statement`, and the frequency resampler).
- `--pit-mode`, `interpolate` and `strict_pit` are gone. There is one policy.
- `run.py` used to hardcode `report_date` and always forward it, silently
  overriding the safe default on every interactive run. It no longer has a mode.
- Verified again end-to-end: FY2023 filed 2024-02-15 attaches from **2024-02-15**
  with `pit_safe=True` and **0** pre-filing values.

### Entry-point audit (found while consolidating)

The default is not the only place a leak can enter. `run.py` resolved a
`pit_mode` and placed `--pit-mode <value>` in the argv it built for `main.py`,
unconditionally. Because it defaulted that value to `report_date`, the
interactive launcher overrode `main.py`'s own (safe) default on every run -- the
leak came back through the front door while `main.py` looked correct. Both
defaults are now removed rather than aligned, so there is nothing to override.

Also noted, and deliberately NOT changed:

- The pre-existing `test_lookahead_raises` validated `report_date` — the wrong
  invariant. It asserted that the merge was self-consistent, which `merge_asof`
  guarantees by construction, so it could never fire. The new tests check the
  public-date boundary instead.

### Two further look-ahead mechanisms, found while verifying (F1b, F1c)

Fixing the merge alone did **not** make the pipeline PIT-safe. Two more existed
downstream. **Both are now fixed** (2026-12); the diagnosis is kept because it
explains why the merge must not interpolate.

**F1b — flow smoothing writes pre-filing days.** *(FIXED 2026-12)*
`frequency_interpolator._distribute_flow` spreads a period total evenly across
that period's business days:

    period_mask = (daily_index >= period_start) & (daily_index <= period_end)

So a Q1 total reported in May is written onto every January–March day — all of
which precede the May filing. This is *documented intent* ("Total assets don't
jump on filing day -- they change gradually"), so it is a modelling choice rather
than an oversight, but the choice as implemented assumes knowledge of a period
before it was reported.

**Decision: gate it, do not accept it.** Measured on a two-filing fixture, the
interpolator produced values on **89 of 89** days before the first filing, and a
later filing changed an earlier day's value (513.19 knowing the June filing vs
500.00 knowing only the March one). A figure that moves when new data arrives is
not a point-in-time figure, so the daily merge no longer interpolates at all --
`merge_statement()` holds each value from its public date. The W/M resampler,
which legitimately needs a smooth series, still interpolates but clamps the
result with `clamp_pre_public()` (41 pre-filing rows measured and removed).

**F1c — `.bfill()` backfills from the future.** *(FIXED 2026-12)*

Ten call sites in `operator1/estimation/` (and two in `frequency_interpolator`)
used `ffill().bfill()`. `bfill` copies a later observation backwards, so an early
gap gets a value that did not exist yet.

**Measured, not assumed.** The three layouts behave differently:

| layout | `ffill().bfill()` | `ffill_bfill_within()` |
|---|---|---|
| leading gap | fills rows before the first real value — **leak** | leaves them NaN |
| mid-frame gap | fills from the next value | same |
| trailing gap | unaffected (ffill covers it) | same |

On the real archived cache (`cache/kaggle/.../M_cache.parquet`, 24 monthly rows
x 342 columns) **27 columns have a leading gap**, and some are severe:
`benchmark_return_1d` and `sector_leader_SMH` are first valid on the *last*
row, `momentum_12_1` a year in, `sma_200`/`macd_signal` a month in. So the leak
was real wherever those columns reached a `bfill`.

`operator1/estimation/fill_safe.py` now provides `ffill_bfill_within()` and
`ffill_bfill_frame()`, which forward-fill, then backward-fill *only at or after*
each column's first real observation. Every case except the leaking one returns
byte-identical output, so this is not a behaviour change for correct data.
All ten estimation sites were converted; a guard test fails if a new
`.ffill().bfill()` appears in `operator1/estimation/`.

`frequency_interpolator`'s two sites are exempt: they are no longer reachable
from the daily merge, and the W/M resampler clamps their output with
`clamp_pre_public()` (verified end-to-end: 0 pre-filing rows).

Neither is outstanding: F1b was resolved by removing interpolation from the
daily merge, and F1c by auditing all ten sites against a measured criterion
(leading gap) and replacing the fill with one that cannot reach backwards.

## F2 (pattern worth adopting): EdgarTools' synonym groups

`edgar/standardization/synonym_groups.py` (verified from source, we already ship
`edgartools==5.19.1`) solves the same problem as our `canonical_translator.py`,
with a cleaner shape:

- `SynonymGroup(name, synonyms, description, namespace, category, basis)` — one
  object per canonical concept, `_synonym_set` giving **O(1) membership**.
- `identify_concept(tag) -> ConceptInfo` — reverse lookup from a raw XBRL tag to
  its canonical name, plus which group and how it matched.
- **Multi-group membership on purpose**: `DepreciationAndAmortization` resolves
  in both income-statement and cash-flow contexts. Our flat dict cannot express
  that.
- **`basis: 'net' | 'gross'`** as first-class metadata. Their documented trap is
  precisely our `InterestPaid` work: `interest_paid` is net of capitalised
  interest, `interest_paid_gross` includes it, and *neither falls back to the
  other*. They keep the two groups separate and tag the basis so a caller cannot
  silently mix them.
- Priorities are justified in comments with real filings (Duke, BHP, TD, Oracle),
  including why an IFRS parent-attributable measure is ordered before the total.
  That is the kind of evidence our own mapping comments mostly lack.
- Scope stated explicitly: tag identity only, not calculated concepts, period
  selection or aggregation.

Worth copying: the `basis` field, multi-group membership, and the reverse index.
Not worth copying: replacing our translator wholesale — ours also handles
profile/ISIN/exchange/currency and non-US taxonomies.

## F3 (architecture worth borrowing selectively): OpenBB's standardization

OpenBB normalises 25+ providers behind one contract, which is the closest
analogue to our 57 clients:

- Two Pydantic models per dataset: `QueryParams` (inputs) and `Data` (one output
  row). "Standard" fields are those declared in the shared base model;
  provider-specific fields are added in the subclass — the boundary is
  **structural, not documented**.
- `__alias_dict__` maps source names to model names (direction differs between
  Data and QueryParams).
- Normalisation rules worth stealing verbatim: **percent as 0.01 not 1**;
  **missing is `None`, never NaN/""/placeholder**; camelCase→snake_case accepted
  without mapping.
- Provider-specific parameters arrive via `**kwargs`, still validated.

We already do parts of this (`_normalize_numeric`, the canonical field map). The
transferable discipline is the explicit "standard vs provider-specific"
distinction and the missing-value rule. Adopting Pydantic for 57 clients is a
large change and should wait for a driver.

## F4 (storage guidance): two-tier split, documented

The PIT guidance is that fundamentals live happily in Postgres at this scale while
**the tick layer stays in Parquet** — which is what we already do (Parquet cache,
`cache/*.json`). Worth recording as a decision rather than an accident.

Also relevant: corporate actions should be stored as knowledge-timed facts and
adjustments applied *at query time*, because pre-adjusted storage is "a rolling
rewrite of the past". We store adjusted series from the providers and do not
maintain a corporate-actions table — a known simplification, not currently a
bug, but it means split history cannot be reconstructed as-of.

## Ranked recommendation

1. **Fix F1** — join on knowledge time. It is a genuine correctness bug in the
   feature path, the columns already exist, and the change is one function.
2. **Adopt F2's `basis` and multi-group membership** in the canonical translator,
   with the reverse index, so `InterestPaid`-class ambiguities are structurally
   impossible rather than fixed one at a time.
3. **Record F3/F4 as decisions** (standard-vs-provider boundary, None-not-NaN,
   Parquet/Postgres split) without a rewrite.

## F5 (to fix): report dates are strings, not calendar-validated dates

Requirement stated by the user, recorded here so it is not lost among the
smaller items: if report timing is a *standard*, then it should not be stored as
free text. It should be a **collapsible list of every possible time** — a start
date and an end date — and that list should be **live**, updating from a
calendar, with the two lists never conflicting with one another.

### What exists today

Dates enter as strings and are only converted at the last moment:

- `canonical_translator.translate_financials` runs `pd.to_datetime(...,
  errors="coerce")` over `filing_date`, `report_date`, `period_start`. Anything
  unparseable becomes `NaT` and is silently dropped later — no diagnosis of
  *why* a date failed.
- Two markets need bespoke parsers (`_normalize_roc_date` for Taiwan ROC years,
  `_normalize_japanese_era_date` for Japanese eras), so "a date" already means
  two different things depending on the market. Adding markets means adding
  parsers; there is no general model.
- Dates are plain columns on the statement frame. There is no object that knows
  a period's start *and* end as one unit, so `report_date` (a period end) and
  `period_start` are correlated only by convention and can drift apart.
- Nothing validates a date against the market's actual trading calendar.

### What already exists and should be built on

`config/frequency_separator.yml` already holds a `fiscal_calendars` block for
**21 markets**, each with:

    exchange: XNYS
    common_fy_ends: [12-31, 09-30, 06-30, 03-31]
    default_freq: quarterly
    freq_prior: {quarterly: 0.8, semiannual: 0.05, annual: 0.15}
    typical_filing_lag_days: 40

That is the calendar and the lag prior in one place. It is currently consumed
only by `frequency_separator`, never by date parsing or the as-of join.

### The design to implement

1. **A period is a range, not a column pair.** Model `ReportingPeriod` with
   `start` and `end` as a single value object, so a period cannot exist with
   half its bounds missing or with `end < start`.
2. **Both bounds are calendar-aware.** They resolve against the market's
   `exchange` calendar: a `common_fy_end` of `12-31` on a weekend resolves to the
   last trading day, not a fixed string.
3. **Live, derived from config.** The list of possible periods is generated from
   `fiscal_calendars` (frequency prior + FY ends) rather than hand-maintained, so
   adding a market's calendar immediately yields its periods. Same spirit as
   `freq_constants.steps_per_year`, which already replaced hardcoded 252.
4. **The two lists must not conflict.** The *event-time* list (periods) and the
   *knowledge-time* list (filings, each with `typical_filing_lag_days` as a
   prior) are related but never merged: a period can exist with no filing yet,
   and several filings can restate one period. Enforce the separation in the
   type, not by convention — this is the same distinction F1 depends on, so
   getting it structural here is what makes F1's fix safe.
5. **Reject, do not coerce.** An unparseable or out-of-calendar date must raise
   with the market and the raw value, rather than becoming `NaT` and vanishing.

### Why it is worth doing rather than patching

F1 (join on knowledge time) is only as sound as the dates it joins on. Today a
bad date turns into `NaT` and the row is dropped without trace, and a period end
is trusted as a literal string. Fixing the join while dates remain
unvalidated strings would move the bug rather than remove it.

### Status

Not started. F1 depends on parts of this (a trustworthy knowledge-time value),
so the two should be planned together.
