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
STATUS: Rung 3 step-4 gate REPRODUCIBLE (F28). Repo-wide review (F29) Tier A COMPLETE:
        `scripts/skill_review.py` reports **no findings** on the whole tree (was 147 in `operator1/`
        plus 73 in `tests/`, which the gate had never covered). The ledger now holds **555 rows,
        R1-R555, contiguous** (recounted 2026-12-31; it read 227 at the 2026-12-22 recount,
        and every round since R227 has appended one row with the same pipe shape). **The per-bucket split was REMOVED on
        2026-12-20, not updated:** the table has three different column shapes (the first ~60 rows
        are 4-column `# | file | defect | severity` with no verdict column at all, later rows carry
        `oracle | verdict | evidence | severity`), so any single bucket count was a function of the
        parser, not of the table -- a re-parse gave 77/61/60-legacy depending on the assumed shape.
        Replacing one underivable number with another would be the same defect twice. What IS
        derived: 555 rows, ids contiguous 1-555, and the 12 rows whose verdict names a behaviour change
        deliberately not applied blind (R43, R118, R120, R125, R126, R127, R136, R143, R151, R152,
        R153, R155) -- counted from the table text, not carried forward.
        9 of my own tooling false positives recorded. The gate scope is now
        `operator1/ main.py dashboard.py backtest_runner.py run.py scripts/ tests/`.
        A clean skill review is NOT a correctness proof: it only detects handlers whose body is
        exactly pass/continue/break, so a handler that logs AND still drops data is invisible to it
        (both real defects in R70 were that shape and needed a hand read). See the "Limitation,
        stated explicitly (R70)" note in plans/repo-wide-review-ledger.md.
        F31 pinned by a guard test; F32 has a plan; F33 contract documented.
        Tier B semantic read covers the F28 set, exception paths of ~60 files, and
        report_generator/fuzzy_pdf_parser probes. ~330 files parsed/swept but NOT read.
ORPHANS: vulture --min-confidence 60 reports **95 unreferenced functions** (re-measured 2026-12-20:
        95 `unused function`, plus 32 `unused method`/`unused class`/`unused property` = 127
        callable findings, plus variables/attributes at the same confidence). It was 102 at the
        start of the 2026-12-19 pass, 98 after the first wiring round, 95 after R131/R132, and
        still 95 after R154-R156 (the R155/R156 additions are tables and a helper that vulture
        sees as used, so the count did not move -- that is the check, not an assumption). Each
        needs a clause-6 outcome (fix / new function / written rethink). Classified by hand so far:
        R117 (5 test-file findings: 4 false positives + 1 dead branch), R118 (horizon vocabulary),
        R119 (get_weight_block + wiring), R120 (_get_horizon_weights dead config), R121/123/124
        (three duplicated weight tables wired), R125/R126 (two dead config blocks disagreeing 5x),
        R127/R128 (79 unread config leaves, guard added), R129/R130 (run-log traceback + header),
        R131 (HKEX parser duplicate removed), R132 (in_bse docstrings corrected),
        R133 (two model_synergies orphans classified), R134 (health-check probes stripped at
        serialisation, blanking 3 dashboard columns), R135 (yoy-shift table duplicated
        PERIODS_PER_YEAR), R136 (freq_constants accessor family classified), R137 (6 async ui.notify calls bypassed the closed-page guard), R138 (dead toast wrappers
        bypassed it too, and the guard could not see them), R139 (deep-probe step detail rendered nowhere), R140 (dead test helper), R141 (clause 20: gate now runs all four tools), R142 (adaptive min-obs threshold could never
        be met; Kish ratio branch was a no-op), R143 (interp confidence computed and dropped), R144 (calibrated confidence tautology, tightness
        floor, 1.82x sigma error), R145 (false split docstring number), R146 (second biased R/S Hurst estimator delegated to the canonical one), R147
        (percentile_rank_score duplicate removed; min_periods added to the live normaliser),
        R148 (half-life misnomer; two unused params removed/fixed), R149 (conflict score None crash, undocumented 1.0 threshold, unreachable sqrt clamp),
        R150 (Yang-Zhang citation false; Hurst estimator limitation classified), R151
        (adaptive_windows cluster: unused particle-noise capability + dead entity-weight table),
        R152 (proxy accessors: unwired reader of written-but-unread confidence; 3 accurate orphans),
        R153 (three scoring_weights blocks nothing reads + finance.dtw_analogs value drift),
        R154 (the freq context was never restored after a per-frequency run; fixed with a
        decorator, 4 of 6 tests fail without it), R155 (ModelConfig: 1 of 9 fields reaches a
        model, and the survival report announced the other 8 as a "Model Reconfiguration"),
        R156 (4 of 5 declared survival dimensions have no consumer; 6 dead accessors),
        R157 (a membership function documented as a sigmoid that is piecewise linear; 2 dead
        helpers), R158 (the two fuzzy aggregation engines disagree on the published flag --
        0.114/unprotected vs 0.591/moderately_protected -- and which one runs depends on whether
        an UNPINNED transitive dep, networkx, happens to be installed), R159 (3 tests were RED
        at HEAD because safe_float now rounds; fixed exactly, not by widening tolerance),
        R160 (http_utils claimed every client routes through it and that it audit-logs; measured
        6 of 59 clients import it, 26 call requests directly, and the log is never persisted),
        R161 (the live Tier-2 extraction docstring named LLMFilingExtractor while the path runs
        the fuzzy PDF parser; the `llm_client` parameter is never read and the promised shared
        client has 0 callers), R162 (logging_setup: `timed` and `log_level` have 0 callers and
        `install_traceback_hook`'s docstring still claimed entry points call it after R129
        measured otherwise; R107's "all six have production references" was wrong for `log_level`),
        R163 (kaggle_registry: the owner-only 0o700 rule lived in an uncalled `ensure_dir`, so
        `record()` created the dir 0o775; now one shared `_ensure_parent`; `show` and
        `last_push_version` have 0 callers and are recorded), R164 (28 AI-slop process-narration
        comments removed, measurements kept), R165 (a hardcoded placeholder supplied 10% of the
        dividend-burn risk score), R166 (45% of the asset-quality score was three literals),
        R167 (the remaining hardcoded-50 terms classified), R168 (CI's first real run failed 8
        tests and all 8 are fixed -- 4 were my own, which had passed locally only because
        PYTHONPATH was exported), R169 (half the growth-quality score was three literals; the
        margin-adjusted term is now computed and rendered, so it is not write-only), R170 (3
        conftest findings: two pytest hooks and a working-but-unused fixture, whitelisted with
        proof), R171 (an autouse fixture whitelisted; a kaggle edit REVERTED under clause 21),
        R172 (my own R165 term took std of abs(), so a +10/-10 oscillation scored like a flat
        series), R173 (two backward-compat multi-frequency entry points nothing calls), R174
        (three LLM-client orphans: two deliberately-kept strategies and one superseded builder),
        R175 (client layer: 2 error classes never raised, 3 methods referenced only from
        docstring examples, 8 zero-reference helpers), R176 (analysis layer: a dead result
        container, an accessor R156's row missed, a test-only reset no test calls, two helpers),
        R177 (a dead duplicate of the sector-threshold table that has DRIFTED: technology debt/equity 5.0 dead vs 4.0 live; pinned by a test).
        R178 (monitoring/quality: an uncalled entry point whose max_workers is never read, an
        uncalled whole-audit wrapper, two uncalled save helpers)
        R179 (main.py duplicated the coverage writer with a 2-key dict and DROPPED pass1_fills,
        pass2_estimates and coverage_per_tier; now calls the canonical helper)
        R180 (the last 9 uncovered orphans classified; extract_yoy_changes looks like a drop-in
        for the inline YoY but changes the window from 8 to 12 quarters)
        R181 (the last orphans: a @runtime_checkable Protocol nothing isinstance-checks, an
        uncalled MC-Dropout pair on the LIVE LSTMWrapper, and the five methods of the class
        R90 recorded as never instantiated). **Every one of the 122 vulture callables is now
        classified** except 2 in kaggle modules, deliberately out of scope by clause 21.
        R182 (a whole-repo slop re-scan found 2 more process-narration comments in test
        helpers; the 11 "used to be" comments were judged and kept as rationale, not diary).
        R183 (the conflict event-score curve was NOT monotonic: 49 events scored 0.219 and 50
        scored 0.177; the middle ramp's denominator was 80 where the documented anchors need 40).
        R184 (a `hasattr(conflict_result, "supply_chain_risk_score")` branch that could never be
        true - the dataclass has no such field; behaviour unchanged, dead branch removed).
        R185 (compute_product_weighted_conflict_exposure documented a 0-1 return and could
        return 1.8; clamped, well-formed inputs unchanged).
        R186 (violence_types was collected over 365 days while conflict_type keys on 90, so an
        old state-based event labelled a quiet country 'civil_war' against intensity 0.0).
        R187 (conflict confidence is documented as availability-based but floors at 0.5 with
        no data measured, because static_lists always counts as a source).
        R188 (conflict_risk makes 3 raw requests.get calls and keeps a private TTL cache, so it
        has NO retry path while http_utils.cached_get already provides one).
        R189 (report_generator's _fmt/_pct rendered NaN/inf as the words 'nan'/'nan%' in
        report tables, at 123 call sites; both now return N/A).
        R190 (the LIMITATIONS section hardcoded "(approximately 2 years)", so a 7-year run
        stated the wrong window; the span is now computed from the dates on the same line).
        R191 (the Data Missingness block read `variable_coverage`, which nothing writes; the
        producer emits `target.coverage_per_variable` as fractions, so the low-coverage list
        never rendered and the section said the data was unavailable).
        R192 (the Product Portfolio section read `hhi`/`lifecycle_stage`/`growth_runway_quarters`
        from `product_segments`, but the 24 segment analyzers return none of them and the real
        values are cache columns; it printed HHI 0.000 and "Unknown" on every run).
        R193 (Recursive Predictions read `n_days_predicted`/`confidence_decay`; to_dict emits
        `total_steps`/`confidence_decay_rate`, so it printed "Days predicted: 0").
        R194 (three of the five investment-scorecard tiers could never score -- their inputs
        were cache columns absent from the profile, so those tiers sat at the hardcoded 50).
        R195 (pre-existing, found by the gate's own skill review: `_load_progress` swallowed a
        corrupt progress file, resetting prior stage results without a word).
        R196 (FrequencyFusionResult.to_profile_dict dropped five fields including
        cross_freq_momentum_score, so the Cross-Frequency Momentum block never rendered;
        the report also read four field names no module produces).
        R197 (the Monte Carlo block read predictions.monte_carlo, which is null, and
        n_scenarios/p5/p50/p95 where the section has n_paths and survival percentiles).
        R198 (the reverse-stress block gated on converged/shocks/distance; the producer
        stores one shock per variable plus triggered_variable, so it never rendered).
        R199 (survival episodes counted one day too many -- the diff == -1 marker is the
        first row back OUT of survival, so a 7-day run reported 8).
        R200 (SignalICResult.to_profile_dict dropped signal_speeds while the report read a
        singular signal_speed, so the Decay column was always blank).
        R201 (both publishers built the fuzzy-protection dict from 3 of 5 dimensions, so
        economic_score/policy_score rows printed N/A on every run).
        R202 (SignalICResult serialised the weak-signal COUNT but not the list, so the
        report's "Weak/noisy signals" line never rendered -- the strong list was published
        and the weak list was dropped, in the same serializer).
        R203 (the Economic Moat block read moat_durability_years, which nothing computes --
        the only occurrence was a test fixture -- while the published per-source components
        were never shown).
        R204 (profile_schema checked sections but not the sub-keys the report renders, so
        R192-R203 were all invisible to it; added AVAILABLE_SECTION_FIELDS and registered
        the missing product_segments key. Running it on the committed profile now flags
        the pre-R200 signal_ic as missing signal_speeds, which is the R200 defect itself).
        R205 (regression introduced by R192: product_metrics._compute_hhi returns 1.0 when
        there is no segment revenue, so a company with 0 product lines printed
        "HHI 1.000 (Very High)". The report now requires n_segments before rendering the
        HHI row; the producer's sentinel is untouched because Monte Carlo reads it).
        R206 (CI caught that regime_vote_weights is a field NOTHING assigns -- my R196 fix
        had added a reference to it, which would have published an always-empty table and
        made the report look like it consults per-frequency voting. Retracted; the pinned
        dead-field baseline was regenerated deliberately for signal_speeds alone, which is
        now genuinely consumed, so the F08 write-only count moved 107 -> 106).
        R207 (the local gate said PASS on a90d7f7 and CI then failed on R206, because the
        gate never ran the repo-wide invariant guards. Added stage 8/8 for the eight
        whole-repository guards; a gate that passes a failing tree is worse than none).
        R208 (the Investment Recommendation turned an unscored profile -- score still at
        its 0 default, no factor recorded -- into HOLD at Low confidence, so a verdict was
        published with no evidence. No factor now reports INSUFFICIENT DATA; a genuine
        +1/-1 tie still holds).
        R209 (the methodology appendix promised a fixed "10,000-path" Monte Carlo run; the
        count is adaptive (DEFAULT_N_PATHS 10_000, but adaptive params pass mc_n_paths and
        the adaptive runner searches 500-50000), so it now reports the run's own n_paths).
        R210 (the SIX "Swiss Dividend Heritage" line could never render: ch_six writes
        dividend_history_years onto the PIT profile, _build_identity_section kept only the
        twelve identity fields, and the report read it inside identity; passed through now).
        R211 (money columns used a hardcoded `$` while identity.currency is CAD, and the
        snapshot column mixed `$2.5B` with a unitless `0.00`; both now use the profile
        currency, and the column carries one unit throughout).
        R212 (the triage card's nine money rows across three sections had the same hardcoded
        `$` for the same CAD listing; the module had no currency reference at all. Same
        `identity.currency` prefix now in all three builders).
        R213 (all 59 report sections were called eagerly inside a dict literal with no
        containment, so ONE None section -- which profile_schema itself reports as an issue --
        aborted the entire 43 KB report. Builders are deferred and each failure is contained;
        0 of 63 None sections crash it now).
        R214 (R213 only covered the fallback path: generate_report's LLM path still built
        _patch_builders eagerly outside that containment, and validate_gemini_report plus
        _build_limitations had six None-section reads. Both paths are now 0/63 crashes).
        R215 (volatility_21d is the std of DAILY returns, but the snapshot row and the
        volatility chart axis both called it "annualised" -- a 15.87x understatement. Both
        labels corrected; the annualised series lives in historical.volatility_annualized).
        R216 (five chart axis labels hardcoded `$` while generate_charts had already read
        identity.currency one line above; now _price_unit / _equity_unit from the profile,
        and a repo-wide scan finds 0 axis/title/annotation strings with a dollar sign).
        R217 (plan B: rust/op1_core PyO3 crate with a working Rust validate_profile wired
        as the primary path, 470-file file-for-file Rust mirror generated by
        scripts/rust_mirror.py, cargo build green, and a Rust-vs-Python parity guard.
        The mirror is scaffolding -- stub bodies, not a translation).
        R218 (first real body converted: json_safe.safe_float in Rust, parity-proved over
        26 inputs + 4 decimals settings with 0 mismatches, Rust path primary with a Python
        fallback; rust/README.md documents the conversion pattern).
        R219 (second conversion: sector_mapper.normalize_sector, an ordered-table matcher;
        table stays in Python, logic in Rust; my first alias table dropped one of 9 entries
        and parity testing caught it; 20 labels, 0 mismatches).
        R220 (HIGH: safe_pickle's allowlist trusted the whole `builtins` module, so
        builtins.exec/eval/__import__/open passed -- the code-execution vectors the
        allowlist exists to refuse; `builtins` removed from the prefix list and the safe
        builtins are admitted by _ALLOWED_EXACT. Found while converting _is_allowed to Rust,
        the third conversion).
        R221 (fourth conversion: jsonl_log.json_safe, recursive JSON sanitiser, 17 inputs
        0 mismatches; also found the earlier conversions had no WIRING guard -- their
        parity tests call op1_core directly, so a dead port would still pass; added
        test_python_json_safe_delegates_to_rust).
        R222 (fifth conversion: provenance _looks_like_secret + _redact_argv, the secret
        redaction on persisted argv; 10 tokens + 6 argv shapes, 0 mismatches; security
        guard that a credential never reaches the output).
        R223 (sixth conversion: ticker_resolver.split_suffix, the ticker suffix rule; the
        known-suffix set stays in Python and is passed in; BRK.B edge pinned, 9 cases 0
        mismatches).
        R224 (seventh conversion: stages.runner _parse_stage_spec + _matches_stage; the
        dotted-prefix trap -- spec "3" must not match "30" -- is stated once in Rust and
        pinned; 8 specs + 6 pairs, 0 mismatches).
        R225 (eighth conversion: economic_planes plane scorer; the plane defs stay in
        Python, Rust owns the scoring rule; my first draft duplicated the result-building
        block and was rewritten to one path; 9 pairs, 0 mismatches).
        R226 (ninth conversion: freq_constants get_hurst_vol_annualization + is_quarter_end;
        the annualisation factor behind R215's mislabel and the CLI quarter-end contract,
        now typed; 8 quarter pairs + 7 Hurst values, 0 mismatches).
        R227 (two more copies of the R106 safe-float helper survived -- hedge_fund/types._sf
        and features/cross_asset_signals._safe; both now delegate to json_safe.safe_float,
        and a tree-wide guard pins zero copies).
        CLOSED CLUSTERS: model_synergies (R99 x3 superseded-by-design, R133 x2 superseded
        wrappers), filing_discoverer HKEX parsers (R131 removed), in_bse docstrings (R132),
        scoring_weights accessors 8 of 9 wired (R119/R121/R123/R124), test-file findings (R117).
        ALSO CLOSED: freq_constants (R135 wired the one duplicate, R136 classified the remaining five).
        STILL OPEN (vulture count is 94): the 12 in
        adaptive_model_params.py, the remaining scoring_weights items, 4 in
        private_company_proxies.py, 4 in adaptive_windows.py, 4 in dashboard.py (_health_card + 3
        toast_*), 3 in cache_handler.py, 2 in monte_carlo.py, 2 in logging_setup.py, 2 in in_bse.py
        (docstrings corrected, wiring is a plan item), 2 in kaggle_registry.py, 2 in
        fuzzy_protection.py, and ~45 single items. Do NOT bulk-delete (clause 15).
BRANCH: feature/qlib-contracts-r1  (HEAD 751d46d, pushed; PR #3 opened 2026-12-20)
COMMIT: **committed and pushed** (user authorized 2026-12-20: "Commit everything to the PR"):
        b365e7b = the R1-R163 review + four-tool gate; 751d46d = R164 AI-slop cleanup +
        clauses 21/22/23. Working tree clean. CI now HAS runs for this tree (push + PR);
        the earlier 50625011592 run was CANCELLED by the newer push, not failed.
TESTS:  the LOCAL full suite does not fit this laptop (timed out at 40 min / 34%). Per standing rule it
        runs on CI. Verified locally instead: 191 passed across every file touched this session, plus
        the gate (421 files, ruff + format + skill review all clean).
MAIN:   f938cdb (untouched; nothing merged)
TREE:   modified (F28 + F29 work not yet committed)
CI:     two marker passes, both required (Qlib's model): -m "not slow" and -m "slow"
        **GREEN on 3bec9f4** (run 50636826100, push event, 2026-12-20): fast pass
        `3226 passed, 99 skipped, 0 failed` in 29m12s, slow pass `4 passed`. The PR-event
        run 50636832099 for the same commit is success too. First green run since
        2af54814, and the first that covers R1-R168.
ROUNDS R511-R521 (all committed + CI-green on the branch):
        R511 model_tests runner surface pinned (no defect); R512/R513 model_diagnostics
        verdict (n/a no longer counted on-track; two cards got their `model` key);
        R514 Rattle researched at source -> clause 24; R515 TTM conventions unified;
        R516 Lintner earnings floor; R517 Altman Z'' partial terms no longer scaled up;
        R518 cross-frequency momentum agreement; R519 cache_handler._resample_dataframe
        SUMMED a flow column across its daily held copies (annual revenue 31800 vs the
        held filing 300) -> now last() per column; R520 model_tests synthetic cache had
        `open` outside [low, high] in 32/100 rows -> bars clamped; R521 stage 7.3 dropped
        three of the eleven result arguments -> three cards reported `not_run` and the
        overall verdict read `low` where the same state scores `high` -> forwarded;
        R522 the documented 70/30 forward-pass blend in aggregate_forecasts was dead
        code (no call site could pass the states; run_prediction_aggregation had no
        parameter) -> wired behind OP1_FORWARD_PASS_BLEND, off by default so the
        output stays byte-identical; 8 dead optional-result imports removed;
        R523 the B3 scenario-weighted price blend is TRIPLY dead (unreachable by
        stage order, reads a non-existent `terminal_median_equity`, and the field
        that does exist is book equity not a price) -> RECORD test only, not a fix;
        R524 the copula sampler read a non-existent `correlation_matrix` and a dict
        `tail_dependence`, so it always returned independent samples (0.0186 for a
        0.9 copula) -> fixed to read `copula_correlation`; R99's "returns real
        values" classification overturned;
        R525 the transfer-entropy result is a DataFrame and two consumers read it as
        an object, so the unified causal network's TE half was always empty and the
        shipped profile leaked pandas internals -> one canonical formatter added.
        R526 the citation guard only matched the `operator1/` path form, so 197
        bare-basename citations were unchecked and 12 were dangling; both guarded.
        R527 Arelle migration plan for the custom US-GAAP XBRL layer (665 lines,
        7 functions) written per clause 7 -- plan only, no code changed.
        R528 the getattr-default class R523 opened, four defects fixed: a phantom
        attribute (`next_expected_filing`) made the whole catalyst-timing feature
        unreachable while its tests passed; a phantom dict key (`predicted_date`)
        made the report render N/A; the `today` PIT seam was omitted at both call
        sites; and R524's fix had left a phantom primary read in the copula sampler.
        R529 the same class, three more: `squared_error` vs the declared `sq_error`
        (a wrong-but-plausible RMSE: 2.0 where 3.1607 was correct),
        `latest_quadrant` vs `current_quadrant` (N/A in the smoke test), and
        `_captured` (dead loop behind a `# pragma: no cover`).
        R530 the phantom-DICT-KEY half: the regime-shift transition table never
        rendered (the matrix was discarded by the producer) and three kelly
        reads sat on a dict that carries seven keys, none of them kelly.
        R531 ADAPTATION: the Arelle XBRL layer began (plan PART 3 boundary built,
        arelle-release[efm] pinned, one real AAPL 10-Q Inline XBRL fixture
        committed). Steps 2-4 of the plan are owed.
        R532 ADAPTATION Step 2: statement_rows() turns an Arelle model into the
        statement frames the pipeline already takes (translate_financials
        -> pivot_to_canonical_wide -> CacheHandler.build_from_filings), with
        statement classification from the filing's presentation roles and
        consolidated selection by context.qnameDims (150/161 contexts).
        R533 CI caught what the stub hid: model.facts is a LIST in Arelle 2.49
        (facts() crashed with 'list' has no attribute 'values'), and a US
        filing needs the SEC transform plugin for ixt-sec 2015-08-31.
        R534 Step 3 harness: arelle_diff.diff_fact_sets classifies every
        mismatch, and is_clean is False while any row is unclassified.
        R535 Fact-count correction: the fixture has 860 fact ELEMENTS (762+98),
        not 1524 -- R531 used str.count (open+close tags). Plus the Step 3
        driver script scripts/arelle_step3_diff.py.
        R536 Diff-key defect: the key lacked the period START, so the 10-Q's
        3-month and 9-month periods ending the same day collided (858 facts
        -> 634 keys). Fixed with context_start_date: 776 keys; conflicts now
        reported instead of dropped.
        R537 Step 4 prerequisite: 5 US-GAAP QNames the Arelle path resolves
        were being dropped by _USGAAP_MAP (case-sensitive namespace strip).
        Ported: fixture qname coverage 31 -> 36, canonical fields 29 -> 32/44.
        R538 Step 3 reader applies iXBRL scale/sign: 726/858 facts carry a
        scale and 54 a sign, so a raw-text read made the diff meaningless.
        R539 the Step 3 diff now RUNS on CI (CI-gated test prints the report;
        asserts both sides loaded and matched > 0, never a clean diff).
        R540 that report was captured and thrown away (capsys + no junit
        system-out) -- now warnings.warn + artifacts/step3_diff_report.json.
        R541 8 more hand-table qnames sourced from the 2025 us-gaap taxonomy
        (17,326 concepts) / data.sec.gov; 4 still owed, never invented.
        R542 Step 3 diff ran on CI (custom 858 / arelle 841, 712 matched, 68
        mismatches). Classified: typed dimensions (4 contexts collapsed onto
        one key) + iXBRL text transforms; SEC ixt-sec transforms cannot load.
        R543 iXBRL text transforms (fixed-true/false/zero, monthname date).
        R544 continuedAt continuations + escaped-markup comparison.
        R545 the report printed only 25 of 68 mismatches; now a full tally +
        every distinct concept + every mismatch in the JSON artifact.
        R546 _strip_markup: unescape entities, strip tags to EMPTY (a space
        was invented at tag boundaries).
        R547 the 17 only_custom rows are the ixt-sec facts (858-841=17);
        new transform_unavailable bucket instead of a wrong dimension cause.
        R548 STEP 3 IS CLEAN: CI 53185244610 matched 765, mismatches 17
        (all transform_unavailable), unclassified 0, is_clean True.
        Step 4 (delete the custom path) is unblocked.
        R549 arelle_filings.py: the accession -> Inline XBRL document locator
        Step 4 needs (accession dashes stripped: 403 vs 200; payload nests
        under filings.recent as parallel arrays).
        R550 the Arelle statement path is WIRED and called first
        (submissions -> select_filings -> load_filing -> statement_rows
        -> translate_financials), with a fail-fast guard when arelle is
        absent; all 9 us_edgar.py ledger citations re-pointed.
        R551 STEP 4 DONE: the 675-line custom US-GAAP XBRL path is DELETED
        (us_edgar.py 2345 -> 1634 lines); the Arelle path is the only one.
        Also closed a citation-guard hole: the brace-grouped form
        was invisible to both regexes and one had drifted past EOF.
        R552 statement_rows empty frames now carry the SIX COLUMNS
        (they came back with zero, so the shape depended on the data
        -- clause 15a), and the file gained its clause-24 contract:
        requires + ensures (the frame values are the UNDIMENSIONED
        facts) + a 4-case table + two broken bodies the CLAUSE must
        refuse. Falsified twice, restored green.
        R553 THE CI HANG, FIXED: my own R550 wiring loaded every
        filing once PER STATEMENT TYPE and threw two frames away,
        so the three dispatchers cost 21 Arelle loads per
        identifier where 7 suffice (7 filings in the window).
        _arelle_statement_frames loads each filing ONCE and
        memoises all three statements per identifier.
        R554 STEP 5 ANSWERED BY MEASUREMENT: filing_date is SEC's
        filingDate DAY, not the acceptance moment (they differ in
        20 of 44 rows) and it is PIT-conservative in 44 of 44 --
        aligning on it can only delay. The docstring said the
        opposite and also named edgartools as primary (deleted).
        Two guards now pin it; nothing did before. Also fixed a
        citation regex that matched inside test_pit_us_edgar.py.
        R555 CLAUSE-22 AI SLOP IN MY OWN DOCSTRINGS: the
        prescribed grep (first version / my first / I wrote) hit
        two comments I wrote this session that narrated the
        process instead of the rule. Rewritten to state the rule
        (offline default cannot be True; ONE load answers all
        three). Net line delta 0, so no citation moved.
        Every round carries the four-tool pass (ruff check + format, vulture, skill_review,
        Serena, repomap) and a clause-24 contract falsified by reverting the fix.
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

## THE RULE — user-mandated, one place (absorbs and supersedes the thirteen numbered rules)

> Thirteen separate rules let each be satisfied locally while the whole was violated. This is
> one rule with seven parts. Every clause is a user instruction, kept with the failure that
> produced it. If a clause and a convenience conflict, the clause wins.

**I. Do no harm.**
1. **Never read `.png` or any raster image** — crashes the session. Red line, no exceptions,
   not even "just to check".
2. **Preserve unrelated work.** Never overwrite, revert, or "clean up" something you did not
   change without saying so. `git checkout` cannot revert an untracked file: verify a revert
   happened rather than asserting it (this was falsely claimed once and the bad rename stayed).
   **AND `git checkout <file>` DESTROYS UNCOMMITTED TRACKED WORK — learned the hard way
   2026-12-20.** To undo a one-line test injection I had put in `main.py`, I ran
   `git checkout main.py`. It restored the file from the INDEX, which had nothing staged, so it
   discarded **all 14,833 bytes of uncommitted `main.py` work** (202,842 -> 188,009 bytes; 4,495
   -> 4,281 lines) — 312 diff lines including R130's log-header fix and `safe_float` wiring.
   Recovered from `/tmp/main_fixed.py` (matching the `__pycache__/main.cpython-312.pyc` source
   size AND mtime to the second), verified byte-identical and re-gated. **Never use
   `git checkout <file>` to undo an edit** — use `edit` to reverse it, or `git stash push -- <file>`
   first. For an untracked file it is not even a revert, just a no-op.
**II. Verify before you claim; claim only what you verified.**
3. **Read the code, not the docs, the plan, or your memory of either.** A plan's unchecked box,
   a docstring, a comment, or a parameter name is a **claim**, not evidence. Measured: a plan kept
   `- [ ]` beside already-vectorised code; a docstring promised `(TA - cash - PPE)/TA` while the
   body computed `(TA - cash)/TA`; a `half_life_days` argument computed a time constant in
   **four** places; a `period_type` column was dropped by a pivot so annual figures were summed
   as quarters (a 6.5x intrinsic value).
4. **No decision on a code path from data alone.** Close a finding only after reading the code
   **and** judging it from two more angles: (a) **coding optimisation** — is the algorithm /
   axis / shape right, or is the code doing the wrong operation? (b) **big-picture logic
   workflow** — what does this path exist to accomplish end-to-end, and does closing it leave a
   caller without its meaning? **"Blocked / inapplicable / deferred / out of scope" is a CLAIM to
   be re-tested from a different angle, never a resting place.** 7.4 was recorded "blocked on
   data" while 16 of 25 markets had a live FX source; `_marchenko_pastur_clean` was called
   "inapplicable" when the real defect was an `(T,N)` vs `(N,N)` shape mismatch.
5. **Display truncation is not evidence.** Terminals, `sed`, and diff views drop lines. Confirm
   structure with the AST, `repr`, or a byte count before acting on what you think you saw —
   this produced 10+ false alarms, including two "TFT is never appended" reads and a "syntax
   error" that was a truncated comma. **It also produced two FALSE SUSPICIONS that only `repr`
   killed:** `threshold_registry.reset_registry` looked like a no-op local assignment (`global
   _registry` was present, dropped by `sed`), and `extract_from_ixbrl` looked like its body had
   fallen inside an `except` handler (the AST shows two separate `try` blocks). Both would have
   been reported as defects. **To correct a documented claim: correcting a docstring ROTS THE
   CITATIONS THAT POINT AT THAT FILE.** Measured 2026-12-20: my R161 docstring fix for
   `filing_discoverer.py` shifted the file, and the citation guard found `filing_discoverer.py:637`
   (R131) pointing past `_parse_hkex_report_date`, which R131 had itself REMOVED — so the citation
   had to be re-pointed to R131's removal note at `:637`. Re-run `tests/test_ledger_citations.py`
   after every docstring edit, and re-check that the NEW line is the right one: the guard only
   proves non-blank.

**III. Fix, don't note.**
6. **Recording a finding is not delivering it.** A row ending at "recorded, deliberately not
   patched" is not an endpoint. Every issue resolves to exactly one of three outcomes, stated:
   (a) **a rigorous fix**; (b) **a whole new function or class**, when wiring alone cannot reach
   the capability (`fit_dynamic_factor` needed a new `DFMWrapper` because the forward pass takes
   one-step wrappers while the DFM is a batch fit); (c) **a written rethink** of what was wanted
   and why it never worked (`train_stacking_meta_learner` competes with C3 and F3 already wired).
   "Deliberately not patched" is a claim to be argued, never a place to stop.
7. **Never author a model from invention.** Adding or repairing a model means **porting an
   expert's structure**: Microsoft Qlib at source, then Google `tf-quant-finance`, then a **named**
   third-party donor (arch, statsforecast, mapie, lifelines, copulae, hmmlearn, filterpy, SALib,
   Optuna, networkx). Cite the donor file and function in the plan. Order, no exceptions for small
   fixes: **research the donor → side-by-side comparison of donor vs our code immediately before
   the edit → list every file and exact change → plan, iterating ripple analysis until a pass
   yields nothing new → only then touch code.** A model change without its own plan document is a
   violation however small it looks.
8. **No masking skips.** A skip that turns "the model produced no result" (or any avoidable
   condition) into green is forbidden. Skips are for genuine environment limits only: an
   unreachable live endpoint, an absent optional dependency. If a skip could be an assertion, make
   it an assertion. **A skip is a hole and holes look identical to passes** — of 94 CI skips
   audited, 90 were legitimate network limits and 4 were mine, each able to hide a broken model.

**IV. Every touch carries the whole review.**
9. **Ruff on everything touched — before, during, and after** — running **both** `ruff check` and
   `ruff format --check`, and **fixing every pre-existing issue found in that scope**, not merely
   reporting it.
10. **Ruff is never a review on its own.** Every ruff run carries the skill-driven review in the
    **same pass**: `scripts/gate.sh` = `ruff check` + `ruff format --check` + syntax compile +
    `scripts/skill_review.py` (silent handlers, computed-then-dropped values, unexplained skips,
    hardcoded secrets). Ruff is an AST linter; it cannot see a test that cannot fail, a value
    computed then dropped, or a handler that hides a failure — the three defect classes this
    engagement kept shipping.
11. **Always use the skills.** Load the relevant skill and act on it; never substitute memory of a
    skill for loading it.

**V. Prove the check can fail.**
12. **A test that cannot fail is a hole.** After writing a guard, revert the fix and confirm the
    test **fails**; restore and confirm it passes. Two measured traps: a tolerance assertion was
    unfalsifiable because the reverted state produced *identical* values (ratio 1.000000) — for
    that shape use a **strict** inequality; and a source-shape assertion passed while the
    dashboard returned HTTP 500 (source shape is not render). When a check reports "clean", also
    prove it would report a known-bad case.
13. **A detector that is wrong is as dangerous as a missing one.** My own scans produced false
    positives (a `_Ticker` rename, a prefix-grep counting `_probe_waf` as 10 registrations when
    the exact-match count was 0, a `log(2)` search that missed `math.log(2.0)`). Fix the detector
    before trusting its silence or its noise.

**VI. Duplication is the defect vector; the orphan pile is not noise.**
14. **Two copies of one rule will drift; find them first.** Every real defect found in the later
    phase came from duplicated implementations: a half-life formula in **four** places (two
    computed `exp(-d/H)`, a time constant, while a half-life needs `ln2/H`); an annualisation
    table in two; a JSON cache helper in **twenty-seven** copies (all ten `_read_cache` copies hid
    `except Exception: return None`, making a corrupt cache indistinguishable from an absent one);
    a `_safe_float` in five (three rounded, two did not — the unrounded one wrote the shipped
    profile JSON, ~40% larger per value). **Before declaring a helper correct, hash and
    behaviourally diff every copy of it**, then make one canonical implementation and a guard that
    fails if a private copy returns.
15. **The orphan pile contains live defects, not just dead code.** A never-referenced function is
    a *hypothesis*, not a deletion candidate — real defects were found inside it (a stacking
    meta-learner reading a key nothing writes, a particle filter throwing away its own
    distribution, a DFM that could not be reached). Classify every orphan by hand to a clause-6
    outcome; never bulk-delete, which destroys documented stubs and designed alternatives along
    with the dead code.
15a. **Every fix gets the Qlib-like structure (user instruction, 2026-12-20).** A fix is not done
    when the behaviour is right; it must also be *regular* in the shape this repo adopted from
    Qlib. Three checks, applied to my own work as well as the diff:
    (i) **the rule lives with the state or the vocabulary it governs** — `freq_constants` owns
    the frequency thread-local, so the save/restore primitive belongs there (`restore_freq`/
    `use_freq`), not copied into the runner and two test fixtures (measured: 5 copies, one
    already forgotten — R154's amendment);
    (ii) **declare, then verify, in BOTH directions** — a declaration table like
    `MODEL_CONFIG_CONSUMERS` needs a test for "declared -> has a reader" *and* "has a reader ->
    declared", or a newly wired field keeps being reported as unwired;
    (iii) **derive the list, do not type it** — `_model_config_field_names()` reads the dataclass
    rather than a hand-written copy, matching `tests/test_metrics_registry.py` deriving the
    metric vocabulary from a live `_bucket` call.

**VII. Respect the platform and the boundary.**
16. **The full suite runs on CI, never locally.** This laptop cannot hold it (measured: 40 minutes
    to 34%). Verify locally with targeted subsets and the gate; never start a local full run.
17. **Nothing is published without authorization.** Commits, pushes, PRs, and any change to a
    published tag need explicit user authorization. State what is uncommitted rather than
    implying it landed.
18. **Use the community's tools, not only my own scans.** Research the community for detectors
    before writing a bespoke scanner, and record what was found (a rule added 2026-12-18 after a
    user report that trimming with ruff had left the code "infested with AI lazy skipping").
    When a failure mode is known, first check whether a known tool catches it — a bespoke checker
    is the last resort, not the first.
19. **Work in English only.** (User instruction, 2026-12-19.) Every deliverable, reply, ledger row,
    plan, code comment, docstring, commit message and log line is written in English — never a
    mixture, never a translation of the conversation's language into the artifacts. The rule is
    about the OUTPUT, not the user's language: a user writing in another language still gets
    English from this project, because the ledger, plans and code are one corpus and a
    half-translated row is unreadable to the next session that resumes from it. Quoted evidence
    (a source string, a foreign-language identifier such as the CJK field aliases in
    `config/field_registry.yml`) is kept verbatim — quoting a value is not composing prose.
20. **Four tools are MANDATORY on every change, not optional extras.** (User instruction,
    2026-12-19.) Ruff alone is not the review. Each pass must run: **`ruff`** (check + format),
    **`vulture`** (dead code at >=80% confidence — anything it reports is read, never ignored),
    **Serena** (LSP symbol lookups: `find_symbol`, `find_referencing_symbols`, `get_symbols_overview`
    for anything the change touches) and **repomap** (`impact` / `trace` / `context` before an edit
    to see the blast radius and the real call path). This is the codified form of 9 + 10 + 18:
    the same pass carries all four, and "the gate passed" means all four ran — not just ruff.
    Practical form: `scripts/gate.sh` runs ruff + format + compile + skill_review + vulture;
    Serena and repomap are queried around any edit (see "Local analysis tools" below for the
    exact commands and the two config gotchas). A finding from any of the four is a claim to
    verify, not a verdict — read it, classify it, act on it.
21. **NO KAGGLE. That is a rule.** (User instruction, 2026-12-20: "Stop wasting your time on kaggle
    it's a dead cause just use Github CI" and "NO KAGGLE that's a rule".) Kaggle is a dead cause:
    upstream Kaggle/kaggle-cli#1169 never dispatches the queue, which is why the dispatch block in
    `dashboard.py` sits behind `if False` (R109). **The full suite is verified on GitHub Actions and
    nowhere else.** Concretely: do not read, extend or wire `operator1/monitoring/kaggle_*.py`,
    the `cache/kaggle/` snapshots or `requirements-kaggle.txt`; do not pursue the stuck-QUEUED
    workaround; use `gh run list` / `gh run view` to verify a commit. A finding in a kaggle_* module
    is still recorded in the ledger if it is met in passing (R163 was), but it is never a reason to
    spend time on the Kaggle path.
22. **The gate's four tools track the code; the ledger tracks the decisions. Keep both current in
    the same pass.** (User instruction, 2026-12-20: "update your damn ledger and use Repomap and
    serene and vulture with ruff to keep track of everything".) A commit that moves code without a
    ledger row is a hole exactly like a skip. Per pass: ruff check + format, vulture, repomap
    `impact`, Serena health-check all run (clause 20), AND the affected ledger row(s) plus
    `RESEARCH_STATE.md` are updated before the commit — not "noted" in a reply.
    **AND there is a second defect class to hunt, not just dead code: AI slop in the code.** (User:
    "make sure there is no leftover defects and AI slop notes in MY DAMN code".) The tests for it:
    * a comment that narrates a PROCESS rather than the code ("I replaced X with Y", "first version
      had a bug", "this used to ...") — the history belongs in the ledger, not the file;
    * a claim in a docstring or comment that the code does not do (measured false: R157, R160,
      R162) — read the code, not the docs;
    * padding: a try/except that swallows, a helper that only exists to re-state a call;
    * a test that cannot fail (clause 12) or a skip that hides a failure (clause 8).
    Every pass greps the touched scope for `first version`, `my first`, `I wrote`, `TODO`, `FIXME`,
    `XXX`, `HACK` and decides on each. `.alphacode/` is instead the ONE permitted place for my own
    research notes, so they never pollute the code corpus.
23. **Regularise every fix with the Qlib structure.** (User instruction, 2026-12-20: "regulize
    Everything with the Qlib structure".) Clause 15a is the checklist: the rule lives with the state
    or vocabulary it governs; declarations are verified in both directions (declared->has reader
    AND has reader->declared); lists are derived from the code (a dataclass, a live `_bucket` call)
    rather than typed by hand; one implementation, one guard that fails when a private copy
    returns. A fix is not done until it is regular by that test.
24. **Contracts follow Rattle: state the rule, and prove the contract can fail.** (User
    instruction, 2026-12-30: "Make sure to make contracts like in Anthropic's new programing
    language Rattle" — then "Make it part of the rule and research the concept probably".)
    `anthropics/rattle` (read at source: README, `skills/rattle/SKILL.md`, `docs/THREAT_MODEL.md`,
    `docs/THREAT_MODEL_DETAILS.md#contracts-that-mislead`) is a Rust-like dependently-typed
    language: **"Rattle functions are annotated with `requires` and `ensures` contracts"**, and
    its threat model states the half that is easy to skip — **"You still need to review the
    contracts and specifications"** and **"A contract can say less than it appears to, without any
    warning."** Its guide gives the discipline: *"A contract can be too weak and still prove.
    Cover each case of the result and the new state, then break the body on purpose and check that
    the build refuses it."* The adapter already exists — `operator1/contracts.py` (R231:
    `Contract(name, requires, ensures, cases)` + `ContractViolation` + `checked`) — so the rule is
    about how a clause is WRITTEN, not new machinery.
    **Every contract/guard test in this repo must therefore carry all four parts:**
    (i) **`requires`** — the precondition over the arguments the case table may assume, or `None`
    when the function answers every input (state which, never leave it implicit);
    (ii) **`ensures`** — the RULE ITSELF, stated over `(args, kwargs, result)`: the actual
    arithmetic or invariant, not a shape check. A clause that only asserts
    "the result is in this enum" or "the result type is right" is too weak and is a
    clause-22 AI-slop defect;
    (iii) **the case table** — the cases that discriminate, not a token few (the module docstring
    is explicit: "The case table is therefore part of the contract's meaning");
    (iv) **the break-the-body refusal** — the Rattle half: a test that substitutes a deliberately
    WRONG body and REQUIRES the clause (not a plain value assert) to refuse it, **and** the
    per-round revert-the-fix falsification of clause 12. A clause that cannot refuse a broken
    body is the clause-12 hole in a new costume (R221's dead port, R513's first `ensures`).
    **Naming honesty is part of the clause** (from "Contracts that mislead"): a pattern that
    silently binds a variable, a name that resolves to the wrong constant, and a spec whose
    meaning depends on module order all "say less than they appear to" — a clause must not rely
    on a name whose meaning the reader cannot check. **Honest limit, stated in
    `operator1/contracts.py` and to be repeated wherever a clause is claimed as proof:** this is
    not a prover. A clause is checked against its case table by RUNNING the function, so it
    catches a wrong answer on a covered input, not a wrong answer in general; the case table is
    the scope of the claim. Rattle is not adoptable here (x86-64 Linux/Bazel, no Python interop,
    C-FFI contracts are axioms) — the discipline travels, the compiler does not.

---

## Local analysis tools (installed 2026-12-19, both verified working)

Two complementary tools. repomap **understands** the codebase (read-only); Serena **edits** with
LSP precision. Neither is an MCP server here — no MCP is connected and ad-hoc launch is refused —
so both are driven from the shell.

**repomap** (SylphxAI/repomap, Rust, MIT, no API key; Node is present):

    npx -y @sylphx/repomap index                    # 656 files, 6864 symbols, 8899 call edges, 2.3s
    npx -y @sylphx/repomap impact <symbol>          # blast radius: callers, files, tests to run
    npx -y @sylphx/repomap trace --from A --to B    # call path
    npx -y @sylphx/repomap context <symbol>         # body + callers + callees
    npx -y @sylphx/repomap search "<natural language>"

Caches to `~/.cache/sylphx` and `~/.cache/repomap` (outside the repo). The 33 MB embedding model is
downloaded once.

**Serena** (LSP; installed into an ISOLATED venv so the project's pinned deps are untouched):

    export PATH="$ALPHACODE_SCRATCH_DIR/serena-venv/bin:$PATH"
    serena project index --name whatisyourname --ls python     # 450 files, 26s
    serena project health-check .                              # headless: exercises find_symbol,
                                                               # find_referencing_symbols, and the
                                                               # LSP round-trip in ~20s, exits 0/1
    serena start-project-server --port 24283                   # HTTP, NOT MCP (interactive queries)

**`uv` must be on PATH for the python language server** — `serena project index` fails with
`Could not find 'uvx' or 'uv' in PATH` unless `$ALPHACODE_SCRATCH_DIR/serena-venv/bin` is first on
PATH (uv lives in that venv). `scripts/gate.sh` stage 7/7 sets it explicitly for the health check,
so the gate does not depend on the caller's PATH.

Query it with `POST /query_project`, header `Authorization: Bearer <auth_secret>` (in
`~/.serena/serena_config.yml`), body `{"project_name": ..., "tool_name": "find_symbol",
"tool_params_json": "<json string>"}`.

Four things that cost time to find, written down so they are not re-discovered:

* `agent_interface: TOOLS` must be set in `~/.serena/serena_config.yml` — REPL mode exposes only
  3 tools and `find_symbol` is not among them.
* `/query_project` accepts **read-only tools only**; `serena_repl` is refused there.
* the parameter is `name_path_pattern`, not `name_path` (the tool raises TypeError otherwise).
* the python language server launches via `uv`, which was absent; `uv` was installed into the
  Serena venv.

`.serena/` is git-ignored beside `.alphacode/`.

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
| F28 | `features/` 5 of 17 steps | **Real I/O inside "pure" pipeline steps**: `compute_cross_asset_signals` (`yf.download`), `compute_options_signals` (`yf.Ticker`), `compute_event_calendar_features` (`yf.Ticker`), `compute_six_proxies` (`requests.get`), `compute_news_sentiment` (`feedparser`→HTTPS). Consequence: **the byte-identical gate was FLAKY, not wrong** — `[True, False, False, False]` over 4 trials, differing column `cross_asset_stress` (0.218181 vs 0.218246). It passed CI only by fetch coincidence. Fixed with an injection seam per step (`close_df`, `options_data`, `earnings_date_override`, `insider_source`, `news_df`) declared as `FnStep.io_args`; `None` keeps production live-fetch behaviour byte-identical | execution + socket-level counter | **FAIL→FIXED** | Gate 3/3 pass; fully-injected pipeline = **0** `socket.socket.connect` attempts. **Took 3 measurements**: pass 1 (yfinance+requests) found 2, missing `event_calendar` (needs truthy `ticker`) and `six_proxies` (needs `market_id=="ch_six"` **and** `isin`); pass 2 found 4, missing `news_sentiment` (feedparser does its own HTTP, invisible to a yfinance stub); pass 3 (socket counter) found the 5th. `news_sentiment` already HAD an unwired `news_df` seam. Also corrected: `llm_client` does **not** gate the news fetch — `degrades_without` names it, but `symbol="AAPL"` alone fetched 13 live articles. Plan: `plans/rung3-step-io-injection-plan.md` |
| F29 | whole repo | **Repo-wide review (user-requested: "all the files").** Tier A swept *every* file mechanically (ruff 440, format 440, `compileall` 397, YAML/JSON 22) plus 8 AST sweeps. **15 real findings (R1–R15) in this batch** — later batches carried the ledger to **R1–R53**, which is where the current count lives; the number here is scoped to F29, not the total. Included: **152** broad `except Exception: pass` guarding real work (143 fixed with *named* logs, 9 justified); `_fit_fast_ensemble` silently shrinking its "4-model ensemble" with **no logging at all in the function**; 34 silent data-fetch/parse swallows across 14 client modules; 3 dead params incl. a `random_state` that implied seeding never performed; `_marchenko_pastur_clean` result discarded while a flag **claimed the denoising happened**; `get_catalyst_tier_weights` computed and dropped so the regime label is reported but its weights are used nowhere; dead `operating_cash_flow` fetch; and **three defects in the report validator** — section presence checked by *substring* (so a report missing sections passed because prose mentioned them), the same bug suppressing the LIMITATIONS section, and a hallucination spot-check neutered by `d2e = None`. Clean sweeps: 0 mutable defaults, 0 bare `except:`, 0 zero-division, 0 `inplace=True`, 0 dataclass mutable defaults, 0 literal `is`-comparisons, and **0** other section-substring checks repo-wide | AST sweeps + per-site inspection + **executing all 36 report section builders** against empty/partial profiles (0 crashes) | **PARTIAL — honest coverage** | Tier A = every file. Tier B = F28 set in full, exception paths of ~60 files, `report_generator.py` validator + reachability + robustness. **~330 files parsed/swept, NOT read.** Ledger: `plans/repo-wide-review-ledger.md`. **6 of my own tooling false positives are recorded there too** (including a `0 == False` bug that reported 471 phantom `== None`) |
| F30 | `operator1/models/forecasting.py:5819` | `_init_model_wrappers` accepted **3 parameters it never read** (`tier_map`, `available_vars`, `random_state`) — and `random_state` was the misleading one: it looks like a seed, so a caller reasonably assumes the wrappers are reproducible, and **no seeding happens anywhere in that function**. Removed from the signature and both call sites | read + AST | **FAIL→FIXED** | verified 0 remaining unused params; 60 forecasting tests pass |
| F31 | whole repo (dataclass fields) | **64 fields referenced NOWHERE + 148 written-but-never-read**, of 1512 annotated dataclass fields. Unreferenced examples: `DCFResult.{riv_intrinsic,riv_excess_return,stochastic_wacc_mean,expectations_label}`, `TierScore.{risk_flag,opportunity_flag,key_narrative}`, `ThesisScorecard.{catalyst,risk_reward}`, `PositionSignalResult.cdar_95`. Write-only examples: `ForecastResult.{kalman,var,tree}_error`, `GraphRiskResult.target_betweenness`, `FrequencyFusionResult.regime_vote_weights`. `AdaptiveModelParams` is the poster case: its docstring promised a "drop-in replacement" for hardcoded constants and **no consumer ever switched** — `pid_default` coexists with the same tuple hardcoded twice in its own module, and `default_contagion_prob` with `graph_risk.DEFAULT_CONTAGION_PROB` | field-qualified AST kernel + per-field grep + guard test | **PINNED (guard added)** | `tests/test_dead_dataclass_fields.py` + generated `dead_dataclass_fields_baseline.json`. Verified both directions: fails on a NEW unconsumed field (naming it) and on a STALE entry. Making them live is a MODEL change → rules 6–8 |
| F32 | `operator1/models/monte_carlo.py:371-374` | **EVT/GPD tail fitted and discarded.** `genpareto.fit()` runs per regime (P5 threshold, `floc=0`, needs >=50 obs and >=5 exceedances) and stores `xi/scale/threshold/evt_fitted` — 4 declarations, 4 writes, **0 reads repo-wide**. The site comment says "for more accurate crisis probability estimation"; sampling still uses Student-t / normal (lines 1614-1619). The estimation half is *correct*; only the use is missing | AST + read | **CLOSED (R32) — diagnostic shipped, tail-draws REJECTED** | `plans/evt-tail-wiring-plan.md` — donor read (SciPy `genpareto`), donor-vs-ours comparison, 8-item ripple. **Decision taken:** the plan's own draws proposal measured *worse* than the existing sampling (PART 0.9), so it was superseded before any code moved; what shipped is the **analytic diagnostic** (PART 2b) which leaves the simulated `survival_probability` byte-identical, so no published figure moves. The plan header had said "No code has changed" while PART 2b said IMPLEMENTED — corrected (R36) |
| F33 | `operator1/features/six_derived_proxies.py:1519` | **R10 sharpened: the function's contract does not fit its caller.** `_marchenko_pastur_clean` is documented to denoise a *correlation* matrix and returns an N-by-N object; the caller holds a T-by-N proxy value matrix. **There is no inverse map without a factor model**, so "wire the result" is not possible at that site. Its three returns are also inconsistent: the T-by-N input from the early exit versus N-by-N from both fitted branches — **proven by execution** (a 2-by-4 input returns 2-by-4, a 200-by-5 input returns 5-by-5) | execution | **CLOSED (R33) — RESOLVED as inapplicable, on measurement** | Contract warning added at the definition. **Decision taken:** measured on real `ch_six` data, **9 of 11** `six_proxy_*` columns are constant broadcasts, so their correlations are 0/0 → `LinAlgError`; denoising cannot recover signal from columns with no cross-sectional variance, so both "wire it" and "it is an unwired improvement" are wrong. The branch now **reports the skip with the count** instead of computing a meaningless matrix. The three options (aggregate in correlation space / drop the call / add a factor model) stay recorded as the paths if the proxies ever become non-constant. The false `six_proxy_mp_cleaned` flag was removed in R10 |
| F34 | `operator1/clients/canonical_translator.py:914` | **Silent DATA loss.** The translator drops every row whose concept has no canonical name and logged it at **DEBUG** — measured live: 2 rows in, 1 row out, **no message at INFO**. Per-market maps hold 25–85 entries while a filing can carry hundreds of concepts, so line items can vanish and the report still reads as complete. Dropping is correct; dropping silently is not | execution (live call) | **FAIL→FIXED** | now a **WARNING** naming count, %, market, statement and the concepts; verified `Dropped 2 unmapped concept(s) of 3 (67%)`. Guard: `tests/test_data_loss_visibility.py`, **proven to fail against the pre-fix code** |
| F35 | `operator1/steps/entity_discovery.py:64` + `main.py:1899` | **`dropped_low_score` written, consumed by nothing** (F09 class). The resolver records every low-confidence entity it rejected, but the only references repo-wide were the declaration, the `append`, and a `len()` in a log line. `main.py` extracted only `discovery_result.linked`, so the report showed "N linked entities" with no hint that M were rejected — while graph-risk, contagion and conflict analyses ran on the smaller graph | grep + read | **FAIL→FIXED** | `main.py` now WARNs with the count and the rejected queries; both branches verified (clean→INFO, dropped→WARNING) |
| F36 | `operator1/features/conflict_risk.py` (1459 LOC) | **Reviewed, no defect.** All 14 divisions guarded (`events_prev_90d > 0`, `if tones else`, `total_w <= 0`, `fatalities_30d <= 0 or saturate_at <= 0`); the single `== 0.0` is a sentinel from `or 0.0`, not arithmetic; zero silent-pass handlers | AST + read | **PASS** | clean |
| F37 | `operator1/steps/multi_frequency_runner.py:96,303-406,740-748` | **A whole FREQUENCY could fail and look healthy.** Regime detection, forecasting, walk-forward and Monte-Carlo each caught at **DEBUG**, so a frequency whose four steps ALL failed produced the same `FrequencyResult` as a healthy one: `forecast_summary={}`, `walk_forward_mae=None`, `survival_probability=1.0`. The summary printed the same line for both, and the dataclass had no field to carry the difference — a consumer could not tell "analysed, nothing to report" from "never analysed" | read + execution | **FAIL→FIXED** | new `failed_steps` field + `_record_step_failure()` that WARNs, per-frequency `DEGRADED:` line and an aggregate count. **The field is read (3 sites)** so it is not the F09 defect it was added to fix — a test asserts that. Both tests proven to fail pre-fix |
| F38 | `operator1/clients/us_edgar.py:1576` | **A complete LLM concept resolver with no caller** (F11/F24). `_llm_resolve_unmapped_concepts()` prompts an LLM to map unrecognised EDGAR labels to canonical fields, validates against `STATEMENT_FIELDS`, logs the count and returns a mapping — **and has exactly one reference repo-wide: its own `def`.** Meanwhile the instance accumulates `self._unmapped_concepts`, which the resolver *does* read. Both ends exist; nothing connects them, so unmapped concepts are permanently lost | grep + AST | **RECORDED (needs plan)** | Wiring is a data-behaviour change (previously-dropped items would reach the statements, moving every ratio) → rules 6–8. A **record test** fails the day someone wires it, forcing the plan + byte-identical evidence |
| F39 | `operator1/clients/jp_jquants_wrapper.py:566` + `operator1/clients/canonical_translator.py:972` | Two more R18 siblings: unmapped J-Quants V2 *columns* and unmapped edgartools *concepts*, both at **DEBUG**. **R551 note:** the edgartools site was DELETED with the custom XBRL path (Step 4 of the Arelle migration); the same class of loss is still reported at WARNING by `translate_financials` (measured: "Dropped 14 unmapped concept(s) of 84 (17%) for market=us_sec_edgar"). Neither is cosmetic — J-Quants builds rows only from `_V2_*_MAP` and edgartools guards the append with `if canonical:` — so the canonical field is **absent** and nobody at INFO was told | AST + read | **FAIL→FIXED** | both now **WARN** with count and names; edgartools keeps its per-label dedupe so a wide filing cannot flood |
| F40 | `operator1/hedge_fund/fusion.py` + `engine.py::_build_scorecard` | **R12 closed, and it was three defects.** (a) *Computed then dropped* (F08): `get_catalyst_tier_weights()`'s result had no field to live in. (b) **Orphan vocabulary**: the table was keyed `T1..T5`, which appear **nowhere else in the package**, while the engine's real tiers are NAMED (`earnings_quality`/`cash_flow`/`balance_sheet`/`inflection`/`valuation`) — `set(catalyst) & set(real)` was **empty**, so the table could not have applied even if wired. (c) **A mislabel**: the inline derivation passed `days_since = filing_age` with `filing_age = 0` when no calendar existed, and `filing_calendar.py` uses `-1` for "unknown" — so **no data and no filing both read as `post_catalyst`**, re-weighting toward the PEAD window on a value nobody measured. My first attempt at the re-keying **invented the numbers**, which measurement caught: translating the ORIGINAL `normal` row through the engine's own ordering reproduces `config/hedge_fund_weights.yml` **byte-identically**, so the table was always a faithful re-expression under a wrong key — the offsets of the other three rows were then kept exactly. One shared `derive_catalyst_regime` serves both consumers (the scorecard is built *before* fusion runs, so two derivations would drift). Consumer is **opt-in, off by default** (`OP1_CATALYST_TIER_WEIGHTING=1`) because re-weighting moves `overall` → grade → sizing (rules 6–8). Two fields added are **read** (serialised by `to_profile_dict`) — the dead-field guard confirms **zero** new dead fields. `""` vs `"normal"` distinguishes "opt-in never ran" from "it ran, nothing to do" | AST + config byte-comparison + execution | **FAIL→FIXED** | `tests/test_catalyst_tier_weighting.py` (22 tests) **and** `tests/test_catalyst_report_visibility.py` (8), **proven to fail against pre-fix code** — 6 failures on the orphan table, 2 on the mislabel (incl. `NaN`, which the old path turned into `ValueError`). Two self-corrections while verifying: (i) my first re-keying **invented the numbers**, caught by the config byte-comparison, and (ii) an earlier revision added a `FusionResult.catalyst_tier_weights` field whose only load was a log line — **write-only, the F08 class this very fix exists to remove, one line below the fix** — removed. That field also exposed a **blind spot in the dead-field guard**: it judges only names unique to one dataclass, so the shared name hid the defect. The hole is now pinned (119 shared names; the guard **proven to fail at 120**) and the removal restored uniqueness, which is why the guard sees the surviving field. Default-state report output **proven byte-identical** to git HEAD; the dead-field baseline was regenerated for R32's `evt_*` gaining readers (148→144), not for new drift |
| F41 | `main.py:4498` → `operator1/report/run_manifest.py` | **The step-health chain had a consumer and NO producer (R34) — and it is the same F09 class as R12, one level up.** R30 wired `RunManifest.step_health` → `step_health_summary()` → `build_run_summary` → the `## Step health` section, and threaded `step_health=` through `_report_run_outcome`. Measured: that function has exactly **one** production caller (`main.py`'s `__main__`) and it passed **three positional args** — never `step_health`. So `manifest.step_health` was always `{}` and every real run printed *"Not recorded"*. Compounding: `run_steps` has **zero** production callers, so no `StepMonitor` was ever built either. The arrangement's stated purpose — a failure seen, named, actionable — was unreachable in production while the report announced nothing was recorded. Fixed with `SiteRecorder` (same `as_dict()` shape as `StepMonitor`, so the consumer needs no branch) + `_record_step_site` at the 17 sequential sites, threaded into the reporter. **Two self-caught defects while building it:** (a) 7 of 17 success records were first inserted at the previous line's indentation, landing inside a neighbouring `if` so they reported the branch, not the step — and my first two guard formulations both passed on the broken file ("is it the last statement" excludes the suspect block; walking from every `try` flags clean sites via nested `try`s); the corrected parent-map guard **fails** on an injected re-indent and passes clean. (b) A non-numeric `duration` raised `TypeError` in `as_dict()` — outside `record()`'s guard — so the recorder could break the run it reports on; coerced at intake. | AST call-site analysis + parent-map AST + execution of the real chain recorder→manifest→summary→markdown | **FAIL→FIXED** | `tests/test_step_health_producer.py`, 13 tests, both wiring and burial guards **proven to fail against the pre-fix state** | **high** — the arrangement was unreachable in production and the report said so |
| F42 | `operator1/hedge_fund/advanced_methods.py` + `tests/test_dead_dataclass_fields.py` | **The largest F08 population in the repo, and the guard that pinned it hid the fix by construction (R38).** `run_advanced_methods` calls 21 helpers (all called, none dead) and `asdict()`s the result into `hf["advanced"]`, so every field reaches the profile — yet **12 of 27** had no reader anywhere. Not stubs: measured on the committed real data, `_compute_moat_score` returns `53.6 (pricing_power, stable)` and `_compute_capital_allocation_quality` returns `75.9`; the plans declare exactly these as intended outputs (5.2/3.2/7.1/7.2/8.2), so the reader was the missing half of a documented intention. **Root cause: the dead-field guard detects reads only via `ast.Attribute` loads and keyword args — but the profile is a DICT, read as `adv.get("moat")`, so a string key is invisible to it.** That both over-reported (8 fields listed write-only that the report renders) and would have refused to register any reader written the natural way. Fixed in two halves: readers in Section 19 (moat, capital_allocation, insider_alignment, equity_duration, factor_exposure, merton_term_structure) — 13 tests, **9 fail** against pre-fix code — and the guard extended to treat string keys as reads, measured at **write-only 144 → 93** (51 false reports removed, **0** justified by a test alone) and **unreferenced 64 → 52**. `fama_french_alpha` is separately identified as a hardcoded `None` stub, asserted distinct from a lost computation. | AST + per-field sweep over BOTH read forms + execution on the real 502×354 and committed statement data | **FAIL→FIXED** | `tests/test_advanced_method_readers.py` (13); guard baseline regenerated; **consequence recorded**: earlier write-only counts were inflated by the same blind spot | **medium-high** — the guard that was supposed to catch this class could not see the fix |
| F43 | `operator1/models/prediction_aggregator.py:3573-3592` + `tests/test_interval_invariants.py` | **The P2 clamp runs AFTER the invariant guard, so `close` intervals are INVERTED in production (R39).** Measured on the committed 502×354 cache: `close/1d point=33.021 [33.021, 2.135]`, `5d [29.352, 2.597]`, `21d [22.014, 2.851]`, `252d [36.690, −1.617]` — the point forecast OUTSIDE its own interval, on every horizon. The DEBUG trace shows the mechanism: `P2 clamp: close/1d 1.49 -> 33.02 (last=36.69, max_pct=10%)` — L3589 replaces the point, then L3591-3592 intersect `lower`/`upper` with bounds derived from `last`, but `upper` had already been narrowed to ~2, so the intersection is disjoint and inverts. **The Phase 3.9 guard sits BEFORE this block, so it validates values that are then overwritten** — it cannot fire on the state it claims to protect. Two fixes: the clamp recentres on the clamped point (**violations 4 → 0**), and a **commit-point invariant** enforces `lower <= point <= upper` after every phase so the property is order-independent. **Two holes in the test that let this through, both fixed:** its fixture used `current_ratio` (where clamp and bounds agree) and its `close` forecast was ~1.5 against a real price of ~88; and `_HORIZON_LABELS` included `63d`, which `HORIZONS` does not define, so that parametrisation was a **permanent skip reading as coverage** — the list is now derived from `HORIZONS` and the skip replaced by an assertion. 3 regression tests added, **2 proven to fail** against the reverted code. Severity recorded precisely: reachable only with a forecast far outside the allowed range (a realistic one is clean on the same cache), but F25 measured upstream ratios of −2365/554890 before its fix, so the invariant should not depend on upstream correctness. | execution on real data + DEBUG trace + invariant/order analysis | **FAIL→FIXED** | `tests/test_interval_invariants.py` (17 tests, 0 skipped) | **high** — wrong bounds for a price variable, with the guard for it unreachable |
| F44 | `plans/hf-sub-stage-split-plan.md` + `operator1/stages/stage7_integration.py` | **A plan claiming a split that was never performed, and an acceptance test that did not exist (R40).** Item 189 ("split `run_hedge_fund_analysis()` into 4 functions") is **not done** — the function still does all the work. The three new "sub-stages" are **observational wrappers**: an AST call scan shows `run_7_5_3_hf_multi_freq` makes 5 call kinds (`append`/`bool`/`hasattr`/`info`/`len`) and `run_7_5_4_hf_fusion` makes 3 (`get`/`info`/`isinstance`) — all reads and log lines, no compute. Their comments say so explicitly ("already called inside run_hedge_fund_analysis() … exists for timeout isolation"); only 7.5.2 does real work (`anchor_mc_survival`). Meanwhile the plan's acceptance item "Test: 7.5.2 failure doesn't block 7.5.3/7.5.4" **had no test**. Added `tests/test_substage_isolation.py` (6 tests) driving the real `run_stages` and registry with injected failures; proven by making 7.5.2 critical, which fails **4 of them**. The limit is stated in both the test docstring and the plan: these tests verify the RUNNER's gating, not the independence of the underlying computation — which cannot be shown because 7.5.3/7.5.4 do not perform any. What the split genuinely buys is telemetry granularity plus MC-anchor isolation. | AST call scan per wrapper + reading each function + execution of the real runner | **FAIL→FIXED (tests added; plan corrected to say what is true)** | `tests/test_substage_isolation.py`; `plans/hf-sub-stage-split-plan.md` items 189-195 now carry their verified state | **medium-high** — a plan and a manifest both implying four independent HF phases |
| F45 | `operator1/models/forecasting.py` + `plans/fix-prediction-accuracy-ath-…md` | **A plan whose verification step was "import check passes", three unverified fixes — and writing the tests found a crash (R41/R42).** The plan's three fixes (adaptive momentum at ATH, MC-percentile override, regime-shift dampening) were all implemented and a repo-wide search found **no test** mentioning `anchoring_52w_high`, `_mom_weight` or `_regime_dampen`. Writing coverage exposed **R41: a latent `UnboundLocalError`** — `max_horizon` was bound only inside `if has_returns:` (`"return_1d" in cache.columns`) but used unconditionally at the per-variable ETS call, so `run_forecasting` **crashed** on any cache without `return_1d` (the committed cache has it, which hid it). Fixed by binding it unconditionally. **Then my own first test was unfalsifiable:** I asserted `at_high <= mid * 1.02` for a fix whose reverted state produces **exactly identical** values (ratio 1.000000), so it passed against pre-fix code. Corrected to a strict inequality after measuring the real effect sizes (1d −0.56%, 21d −1.52%, 252d −14.6%); the reverted run is now **2 failed / 7 passed**. Fix 2 had no coverage either, and verifying it is what surfaced the real inversion bug (R39). | execution on real + synthetic frames; deliberate revert-and-rerun to prove falsifiability | **FAIL→FIXED** | `tests/test_prediction_accuracy_fixes.py` (9 tests, 2 **proven to fail** pre-fix); plan checkboxes now carry their verified state | **high** — an unconditional crash plus three unverified model behaviours |
| F46 | `plans/hf-analysis-full-implementation-plan.md` methods 1.3 / 7.4 | **Two of thirty declared HF methods are unimplemented, my stated prerequisite for one was wrong, and the donor order is now exhausted and recorded (R43).** A per-method probe put **28 of 30** implemented and wired; **1.3 Options-Implied PD** (Carr & Wu 2011) and **7.4 FX Translation Risk** are absent under nine name variants plus the configs. I first wrote that 1.3 needed only an argument threaded into `run_advanced_methods`, "the value exists in the pipeline" — **measurement disproved it**: `compute_options_signals` holds `calls_df`/`puts_df` as locals, but `OptionsSignalResult` persists **7 aggregates** and no price or strike, so the OTM put surface is **discarded** and 1.3 is blocked on data plumbing first. Standing rule 7's order was then exhausted at source: vendored Qlib (14 files) covers neither topic; `tf-quant-finance` absent; `py_vollib`/`QuantLib`/`mibian`/`empyrical`/`pyfolio` all uninstalled; the installed set (arch, MAPIE, sklearn, scipy, statsmodels, scikit-fuzzy) offers primitives but no Carr&Wu or FX-translation structure. One donor WAS read: `py_vollib`'s `vollib/black_scholes/implied_volatility.py` (105 lines) — the price→vol inversion half. Both remain **specified, not implemented**, deliberately: writing a model from a paper citation rather than a ported structure is the failure mode rules 6–8 forbid. | AST field read + donor survey (vendored trees, installed specs, one repository fetch) | **DOCUMENTED — blocked by rule 7 and, for 1.3, by discarded data** | plan carries the measured blocker + exhausted donor order + the correction of my earlier claim | **medium** — two declared intentions unimplemented with a prerequisite I had mis-stated |
| F47 | CI process + `scripts/ci_monitor.sh` | **CI was monitored by a process that could not report a result, there is now a tool — and it immediately established that CI has NEVER run on the current work.** The replaced process: a LOCAL full-suite run (contradicting rule 3), polled twice, then cancelled at 37 min with **no output** — no evidence either way. Replacement: `scripts/ci_monitor.sh`, which delegates the wait to `gh run watch --exit-status` (structure ported from **gh-dash**, read at source: `internal/tui/components/prssection/watchChecks.go`, which uses `gh pr checks --watch --fail-fast`; the lesson being "never hand-roll polling"). Measured design inputs: CI wall clock **29–34 min** (8 runs), ONE `tests` job with fast+slow passes, junit artifacts uploaded `if: always()`. **Three bugs found by running it:** `--diagnose` resolved the latest run and diagnosed a *success* instead of the actual failure; an escaped-quote f-string crashed Python; and the failure path printed **"RESULT: failure (exit 0)"** because `rc=$?` was read after `fi`. All fixed and re-verified by execution (success→0, failure→1, no-runs→8). **The finding that matters:** `gh run list` shows **0 runs for HEAD `7f68dc3`** — the newest run is `2af54814`. So the R34 step-health producer, R38 readers, R39/R41 fixes and all ~105 uncommitted files have **no CI evidence**, and no local full-suite run exists to stand in (rule 3 forbids one). Recorded as a gap, not glossed. | execution against real runs (1 known failure, 2 successes, 1 no-repo) + `gh run list` per-sha join | **FAIL→FIXED (tooling); CI GAP OPEN** | `tests/test_ci_monitor.py` (18 tests; the exit-code test **proven to fail** when the `rc=$?` bug is reintroduced); scheduled wake `sched_03ff6a1f65914bc4949c0bcbee9f7ef1` at 14:14:47Z to re-check | **medium-high** — monitoring produced no evidence, and the gap it hid is 105 files wide |
| F48 | `plans/hf-analysis-full-implementation-plan.md` 7.4 | **The last unimplemented HF method is blocked on data, and measuring it corrected my own description of the inputs twice (R45).** 7.4 FX Translation Risk needs per-region shares + per-region FX rates. Half exists: `geo_segments` is `dict[str, float]` and reaches the advanced call site via `_compute_sotp`. The rates do not: `macro_data` comes from `fetch_macro(country_iso2, ...)` for the **home country only**, its one currency indicator is `official_exchange_rate_lcu_per_usd` — a **level**, not a return, which my earlier note called "currency returns" — and `_series_to_yearly_df` resamples macro to **annual**. The daily cache has one FX-ish column (`usd_momentum_21d`). No per-region series, no foreign-currency rate at all, so a "per 10% USD move" figure would be computed against numbers never fetched. With 1.3 now implemented (known-answer test, 23 passing), **7.4 is the only declared HF method left and it cannot be built without new data plumbing** — recorded as blocked-on-data rather than attempted. | AST/grep of the macro producer, the canonical mapping, the resample helper, and the cache inventory | **DOCUMENTED — blocked on data** | plan carries file-level evidence; both my earlier misstatements corrected in place | **medium** — the final declared HF intention is data-blocked |
| F49 | CI collection of the new tests | **The new tests are verifiably collected by CI's exact filter, and none of them needs network, gh auth, or a local parquet — so the only thing missing is the run itself.** Measured with CI's own command (`pytest tests/ -q -m "not slow"`): **3020 tests collected (4 deselected)**, **129** of them from the nine new/edited files (options_implied_pd 23, ci_monitor 18, prediction_accuracy_fixes 9, interval_invariants 17, substage_isolation 6, advanced_method_readers 13, step_health_producer 13, catalyst_tier_weighting 22, catalyst_report_visibility 8). **None carries `@pytest.mark.slow`**, so all run in the fast pass. Network/gh-auth/parquet audit: only `test_ci_monitor.py` shells out, and only to `bash -n` (an offline syntax check) — its other "network" matches are string assertions on the script source. That test now **skips only if bash is genuinely absent** (rule 9: a skip that could be an assertion is a hole) and CI is `ubuntu-latest`, which always ships bash, so it executes there. **Conclusion: the CI gap is not a coverage gap — the tests would run; they simply have not been given a commit to run against.** | CI's exact collection command + a per-file count + a dependency audit of each new file | **VERIFIED (no run needed)** | every count above came from pytest, not from estimation | **medium** — narrows the open gap from "unknown coverage" to "known tests, no commit" |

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
| 4 | **Rung 3 step 4 -- switching the 35 call sites over** | **Not done, deliberately.** The gate now EXISTS *and is reproducible*: `test_run_steps_is_byte_identical_to_manual_sequencing` proves `run_steps` output equals manual sequencing exactly (17 steps, `DataFrame.equals`, not a tolerance), with the five fetching steps injected so it no longer depends on live market data. Before F28 that gate was **flaky** (`[True, False, False, False]` over 4 trials) and passed CI only by fetch coincidence. What it still does NOT prove is that production output is unchanged for every real input -- that needs a full pipeline run against real data, which no local cache supports (`cache/mf/M_cache.parquet` is 14 monthly rows; the daily caches are gone). So step 4 remains a decision for someone with runnable data |
| 5 | **F28 -- 5 feature steps perform live I/O** | **DONE.** Declared as `FnStep.io_args` with an injection seam each; `None` keeps production behaviour byte-identical. Gate 3/3; fully-injected pipeline = 0 socket connections. Plan: `plans/rung3-step-io-injection-plan.md` |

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
| EVT/GPD tail draws (R17/F32) | **Rejected on ground truth, not deferred.** The plan's draws proposal measured *worse* than the existing sampling; the **analytic diagnostic** shipped instead (R32), leaving the simulated `survival_probability` byte-identical. Do not re-open the draws approach without new evidence that it beats the current path on the real cache. |
| `_marchenko_pastur_clean` (R10/F33) | **Inapplicable, not unwired (R33).** 9 of 11 `six_proxy_*` columns are constant broadcasts, so the correlations are 0/0 and `eigvalsh` raises. Denoising cannot add cross-sectional variance that is not there. The branch reports the skip with the count. Re-open only if the proxies gain variance. |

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
