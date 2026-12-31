# Plan: replace the custom US-GAAP XBRL layer with Arelle (EDGAR/US)

*2026-12-31. Status: PLAN — **not implemented**. **[V]** = verified this session,
measurement shown. **[D]** = design decision with its reason.*

Requested by the operator: *"I think i should replace the parts that are full of slop with
Arelle that will get me a lot of work done"* — with the explicit boundary that Arelle owns
the **parsing / mapping / validation** layer only, and the **point-in-time** layer stays
ours.

**Scope discipline, stated before anything else:** this plan touches `us_sec_edgar`
**only**. `eu_esef_wrapper.py` (34 xbrl mentions), `kr_dart_wrapper.py` (16), `ch_six.py`
(2) also parse XBRL and are **out of scope for this plan** — the operator's own instruction
is *"Repeat per market... Don't let the migration sprawl into the other 24."* They are
named in PART 6 as the follow-on, not silently included.

---

## PART 0 — What is actually there now **[V]**

Measured this session on `operator1/clients/us_edgar.py` (2,209 lines, AST function spans):

| # | Function | Lines | Job | Disposition |
|---|---|---|---|---|
| 1 | `_parse_edgartools_period` | L1463-1502 (40) | parse `'FY 2025'`/`'Q1 2025'` period strings | **keep** — date-shape normalisation is ours |
| 2 | `_fetch_statement_edgartools` | L1504-1685 (182) | drive edgartools' DataFrames into rows | **delete** — Arelle fact extraction replaces it |
| 3 | `_llm_resolve_unmapped_concepts` | L1687-1760 (74) | LLM map of unmapped labels | **rethink** (PART 2, last row) |
| 4 | `_build_filing_date_map` | L1762-1780 (19) | `report_date -> filing_date` | **keep** — this is the PIT layer |
| 5 | `_map_edgartools_concept` | L1782-1933 (152) | 3 label tables + a fuzzy substring chain | **delete** — the slop |
| 6 | `_map_xbrl_concept` | L1936-2012 (77) | 3 XBRL-name tables (contract 206 / R415) | **delete** — Arelle's concept model replaces it |
| 7 | `_fetch_statement_fallback` | L2016-2136 (121) | sec-edgar-api `companyfacts` path | **delete** — same facts, third copy |
| | **Total custom surface** | **665 lines** | | |

Plus, outside the function spans:

* `_EDGARTOOLS_META_COLS` (L1451) — a column blacklist that exists only to work around
  edgartools' DataFrame shape.
* The `for annual in (True, False)` / `periods = 8 if annual else 12` loop and the
  `cutoff = pd.Timestamp.now() - pd.Timedelta(days=730)` window inside `_fetch_statement_edgartools`.
* The accounting-identity check lives **elsewhere** — `llm_filing_extractor.py:985-996`
  (assets ≠ liabilities + equity at a 5% tolerance). It is not in `us_edgar.py` at all.
* **No EFM validation and no calculation-consistency check exists anywhere.** Measured:
  `grep -n "calculation|consistency|_validate" us_edgar.py` returns nothing; the only
  XBRL-adjacent checks in the tree are the identity check above and a segment-confusion
  hint in `fuzzy_pdf_parser.py:714`. This is the capability the migration **gains**.

**Tests that pin the surface being deleted [V]:** `tests/test_contracts_us_edgar_xbrl_map.py`
(198 lines, contract 206 / R415), `tests/test_contracts_us_edgar_periods.py` (186),
`tests/test_contracts_us_edgar_proxy_holders.py` (230), `tests/test_pit_us_edgar.py` (131).
The first of these is the one the operator named as *"contract 206"*.

**Availability [V]:** neither `edgartools` nor `arelle` is installed in `.venv`
(`pip show` → not found); `requirements.txt:63` pins `edgartools==5.19.1` and
`sec-edgar-api==1.1.0`. `pip index versions arelle-release` → **2.49.0 available**.

---

## PART 1 — The donor, read at source (clause 7) **[V]**

Read this session, not remembered:

* `https://arelle.readthedocs.io/en/latest/` — Arelle is an *"end-to-end open source XBRL
  platform"*; features claimed: XBRL v2.1, XBRL Dimensions v1.0, XBRL Formula v1.0,
  Taxonomy Packages, xBRL-JSON, xBRL-CSV, **Inline XBRL v1.1**, Units Registry; *"Certified
  by XBRL International as a Validating Processor"*; and — in the vendor's own words —
  *"Support for filing programme validation rules: **Edgar Filer Manual validation (US
  SEC)**"*. Also **SEPA/ESEF, HMRC, CIPC, FERC** validation rules. *"The SEC develops and
  maintains the EDGAR plugins."* License **Apache 2.0**.
* `arelle/api/Session.py` (read at `raw.githubusercontent.com/Arelle/Arelle/master/`) —
  *"The `arelle.api` module is the supported method for integrating Arelle into other
  Python applications."* The API is:
  `Session()` → `session.run(RuntimeOptions(...))` → `session.get_models()` →
  `session.get_logs("json")` → `session.close()`. It is a context manager
  (`__enter__`/`__exit__`).
  **Two facts from the source that shape this plan:**
  1. **A module-level `_session_lock` and a hard warning** — *"Arelle uses shared global
     state (PackageManager, PluginManager) which is NOT thread-safe. Only ONE Session can
     run at a time across the entire process... Use a process pool instead of thread
     pool for parallelism."* Any parallel market loop must not share one process.
  2. `Session._check_thread()` raises `RuntimeError` if a Session is used off its creating
     thread.
* `arelle/RuntimeOptions.py` — the fields this migration needs exist with these exact
  names: `entrypointFile` (the filing), `validate`, `validateEFM`, `validateEFMCalcTree`,
  `validateHMRC`, `packages` (`list[str]` — **taxonomy packages, the cache**),
  `cacheDirectory`, `plugins` (e.g. the EDGAR/EFM plugin), `internetConnectivity`
  (`"online"`/`"offline"`), `workOffline`, `factsFile` / `factTableFile` +
  `factListCols` / `factTableCols` (structured fact output), `logFile`, `logLevel`,
  `logFormat`, `disclosureSystemName`, `validationExitCode`, `keepOpen`, `uiLang`,
  `disablePersistentConfig` (the dataclass sets it only via constructor), `pluginOptions`
  (an `InitVar` dict that raises `RuntimeOptionsException` if a plugin option collides
  with a base option).

**What the donor does NOT provide, so it stays ours (confirmed against the source):**
Arelle loads a filing and reports **facts with their contexts** — `context.endDate`,
dimensions, units. It has no notion of `available_at`, no notion of a company profile, no
notion of a score, and no notion of a prediction. **Everything in the operator's "stays
yours" column is absent from the donor API, not merely hard.**

---

## PART 2 — Replacement map (the operator's table, made concrete) **[D]**

| Custom surface | Arelle | Why |
|---|---|---|
| `_map_xbrl_concept` (L1936-2012, contract 206/R415) | **delete** | Arelle's concept model *is* the US-GAAP taxonomy; the three hand tables are a partial copy of it |
| `_map_edgartools_concept` (L1782-1933, 152 lines + fuzzy substring chain at L1877-1900) | **delete** | the slop the operator named; Arelle resolves concepts by QName, not by substring |
| `_fetch_statement_edgartools` (L1504-1685) | **delete** | replaced by Arelle fact extraction; the `periods=8/12` loop and the 730-day `now()` window go with it |
| `_fetch_statement_fallback` (L2016-2136, sec-edgar-api companyfacts) | **delete** | third copy of the same facts |
| `_EDGARTOOLS_META_COLS` (L1451) | **delete** | a workaround for edgartools' DataFrame shape, meaningless once facts come from Arelle |
| hand-rolled calculation consistency | **new capability** | `validateEFMCalcTree` — currently this does not exist at all |
| EFM validation | **new capability** | `validateEFM` — currently does not exist at all |
| tag fallback chains / taxonomy resolution | **delete** | `RuntimeOptions.packages` loads the taxonomy packages; Arelle resolves the DTS |
| `_build_filing_date_map` (L1762-1780) | **stays** | PIT: report_date → filing_date |
| `available_at` stamping, cache invalidation, leakage guards | **stays** | ours, and it must not move into the adapter |
| `score_runs.py` grading loop | **stays** | ours |
| report generation + citations | **stays** | ours |
| `ticker -> CIK` mapping | **partial** | `edgartools` or SEC `company_tickers.json`; normalisation stays ours |
| `_parse_edgartools_period` (L1463-1502) | **stays** | date-shape normalisation is ours (and R414 pins it) |
| `canonical_translator.translate_financials` | **stays** | the canonical field vocabulary is this repo's, not a standard's |
| `_llm_resolve_unmapped_concepts` (L1687-1760, 74 lines) | **rethink — stays, unwired, and NOT fixed by this migration** | R22 recorded it: a complete LLM concept resolver with **zero callers**, so unmapped concepts are permanently lost. Wiring it is a data-behaviour change (it would start adding previously-dropped line items and move every downstream ratio), which is why R22 needs its own plan. Arelle's concept model makes *most* of its job unnecessary — a concept Arelle resolves no longer needs an LLM guess — so the honest sequence is: measure the residual unmapped set **after** the migration, and only then decide whether a resolver is still needed. Deleting it now would be deleting a recorded, unfixed finding. |

**The rule the operator stated, kept verbatim in the plan so the next session can apply
it without re-deriving it:** *if the logic exists in the XBRL specification or the EDGAR
Filer Manual, Arelle owns it; if it exists because this repo sells reports, we own it.*

---

## PART 3 — The adapter boundary (the trap the operator named) **[D]** + **[V]**

The operator's warning: *"Don't wrap Arelle in your own abstraction. If you write XBRLClient
that wraps Arelle and exposes your own fact model, you've just re-created contract 206 with
extra steps."*

That is a real trap and this plan is built to avoid it. Concretely:

1. **Arelle's own model is the boundary type.** `session.get_models()` returns
   `ModelXbrl` objects from `arelle.ModelXbrl`; facts are `ModelFact` with `.qname`,
   `.contextID`, `.unitID`, `.xValue`/`.value`. The one conversion allowed is a **flat
   dataclass of exactly those fields plus the context fields we read** — no logic, no
   taxonomy knowledge, no fallback, no mapping table. Everything downstream (PIT stamping,
   canonical names) reads that flat record.
2. **The flat record is defined ONCE and derived, not typed** (clause 15a(iii)): a single
   `@dataclass FactRecord(qname, value, unit, context_end_date, dimensions, filing_id)` in
   the new module, with a test asserting the field list equals the dataclass
   (`_field_names()` from the dataclass, the `tests/test_metrics_registry.py` pattern).
3. **No `XBRLExtractor` / `XBRLClient` class with our own fact model.** The module holds
   *functions*: `load_filing(filing_path, packages_dir) -> ModelXbrl`, `facts(model) ->
   list[FactRecord]`, `validate(model) -> list[dict]`. No state, no hidden mapping.
4. **The conversion happens exactly once**, at the edge, and the tests pin the *shape of
   Arelle's model*, not a re-implementation of it.

---

## PART 4 — Migration sequence (one filing first, as instructed) **[D]**

Nothing below is implemented by this plan. Each step names its gate.

### Step 0 — dependency and an honest cold-start budget
* add `arelle-release==2.49.0` to `requirements.txt` (pinned, beside `edgartools`).
* The taxonomy store is cached on disk and **reused across runs** — the operator's own
  pitfall. Concretely: `RuntimeOptions.cacheDirectory` + `packages` pointed at a repo-cache
  directory, and a test that asserts the directory is populated on the first run and **not
  re-downloaded** on the second (a timing test is not evidence; assert on the cache
  directory's mtime or the absence of network calls).
* **Gate:** `pip install` into `.venv`, `import arelle.api.Session` succeeds, and a full
  run with `internetConnectivity="offline"` after one online prefetch.

### Step 1 — pin ONE filing as a fixture
* Choose **one** AAPL 10-Q accession number and freeze the *entire filing* (the
  Inline XBRL document plus the taxonomy packages it references) under `tests/fixtures/`.
  The fixture must be committed — a test that downloads is not a fixture (clause 8: no
  masking skips).
* **Gate:** the fixture loads with `internetConnectivity="offline"`.

### Step 2 — extract facts twice, to JSON
* once through the **current** `USEdgarClient` path (`edgartools`), once through Arelle;
  both written to JSON with the fields Arelle exposes.
* **Gate:** both JSON files exist and are non-empty.

### Step 3 — diff the fact sets (the step that decides what is a bug)
* Diff on: **local/QName name, context end date, unit, value, dimensions**.
* **Every mismatch is classified into exactly one of two buckets** and recorded in the
  ledger row for this round:
  * **a bug in the custom parser** (e.g. a concept the hand table dropped — the
    `# Unmapped edgartools concept` warning at L1646 is the evidence such drops happen) →
    delete path;
  * **a real edge case we must preserve** (a concept Arelle resolves differently, a period
    our parser got right) → keep path, named explicitly.
* **Gate:** the diff report is committed, every mismatch classified, none left "TBD".

### Step 4 — delete the custom path for THAT filing only
* Delete `_map_xbrl_concept` + `_map_edgartools_concept` + `_fetch_statement_edgartools` +
  `_fetch_statement_fallback` **only after Step 3 is clean**, and re-point the three
  contract tests (R415's `test_contracts_us_edgar_xbrl_map.py` and its R414 period cousin
  must be **marked superseded**, not silently deleted — PART 5).
* **Gate:** the fixture's facts are byte-identical before/after the deletion, asserted in
  the test, plus `test_pit_us_edgar.py` still passes (the PIT layer is untouched).
* **Do not touch `eu_esef_wrapper.py`, `kr_dart_wrapper.py`, `ch_six.py` in this step.**

### Step 5 — move the point-in-time stamp to sit AFTER Arelle
* `available_at` reads **Arelle's** `context.endDate` and the filing's acceptance
  timestamp — not the XML. The stamping code lives where it lives today
  (`_build_filing_date_map` + the PIT registry at `operator1/clients/pit_registry.py:86-87`),
  and **must not move into the adapter**.
* **Gate:** a test that a filing's `available_at` is **not earlier than** its acceptance
  timestamp and **not later than** the first run that could have seen it — the leakage
  guard the operator named. A negative control: a filing dated after the as-of date must be
  invisible.

### Step 6 — repeat per market, one at a time, later
* `eu_esef_wrapper.py` next (ESEF validation is the same Arelle feature set), then
  `kr_dart_wrapper.py`, `ch_six.py`. Each gets its own plan and its own fixture.
* **Gate:** one market per PR, each with its own Step 1–5 diff.

---

## PART 5 — What happens to the ledger and the tests **[D]**

**The operator's instruction, kept:** *"Do not delete rows. Mark them superseded... Rewriting
history defeats the point."* Measured **[V]**: the ledger currently has **no** `SUPERSEDED`
convention (the only occurrence of the word is inside one row's prose), so this plan
establishes it:

* A new section heading in `plans/repo-wide-review-ledger.md`:
  **`## Superseded by Arelle`**, added **once** (not a row per deleted function), linking
  the exact commit that removed the code.
* Each affected row keeps its text and gains a suffix, exactly in this shape:
  `**SUPERSEDED by Arelle ingestion — commit `<sha>`**`.
* Named by row id, not by paraphrasing the row **[V]**: the rows that own the deleted
  surface are **R415** (contract 206, `_map_xbrl_concept`), **R414** (the period parser —
  stays, but re-check its text), **R22/R23** (the LLM concept resolver), and the row that
  first recorded the XBRL tables. The operator's "R206/R207/R208" are **not** the repo's
  row ids — the repo's R206 is `frequency_fusion.regime_vote_weights`, and R207 is
  `scripts/gate.sh` **[V]**; this plan uses the repo's own ids so the trail stays true.
* **Tests — measured, not guessed [V].** Four files touch this surface; only some break:
  * `tests/test_contracts_us_edgar_xbrl_map.py` (7 tests) pins **`_map_xbrl_concept`** as its
    subject (`XBRL_CONTRACT.check(USEdgarClient._map_xbrl_concept)` at :127, plus six direct
    tests). **All 7 go superseded with the function** — docstring line + ledger row, not a
    silent delete.
  * `tests/test_contracts_us_edgar_periods.py` (8 tests) pins **`_parse_edgartools_period`**,
    which **stays** — and its own docstring says so: *"NOT pinned here:
    `_fetch_statement_edgartools`, `_map_edgartools_concept`, ..."* (:42). **It does not
    break** and needs no edit.
  * `tests/test_pit_us_edgar.py` (12 tests) **patches** `_fetch_statement_edgartools` in three
    tests (:58/:66/:74) and has a local `_select_consolidated` helper whose docstring says it
    *"mirrors the selection rule used by `_fetch_statement_fallback`"* (:105) — that helper is a
    **copy of a rule that is being deleted**, so it must be re-derived against Arelle's
    dimensional handling (Arelle resolves dimensions, so the `frame`-field heuristic this copy
    encodes becomes unnecessary) or the three patch-based tests re-pointed at the new path.
  * `tests/test_data_loss_visibility.py` holds a **record test** (`test_llm_concept_resolver_is_recorded_as_unwired`, :299-344) asserting the LLM
    resolver exists **and has zero callers**, and it FAILS on purpose if a caller appears
    (*"that is a data-behaviour change... record the change in the ledger (R22)... then delete
    this record test"*). The migration must not add a caller silently; if it makes the resolver
    obsolete, that is the R22 row's decision, not a side effect of the parser swap.
  * `tests/test_ledger_citations.py` is the automatic check that the superseding is complete:
    R526's guard covers both citation forms, so a ledger row left citing a deleted line fails.
* **Nothing in this plan edits the ledger until the code commit that removes the code
  exists** — the supersede marker links a real `<sha>`.

---

## PART 6 — The pitfalls the operator named, each with its mitigation **[D]**

| Pitfall | Mitigation, concrete |
|---|---|
| Arelle is not fast on cold start; it fetches and caches taxonomies | Step 0: `cacheDirectory` + `packages` in a repo-cache dir, reused across runs; a test asserts no re-download on the second run |
| Python API ergonomics are rough (`ModelManager` + `Cntlr` + `webCache`) | Use `arelle.api.Session` + `RuntimeOptions` (the documented supported entry point, read at source in PART 1); budget a day for the first working extraction |
| EDGAR plugin rate limits when looping filings | per-filing extraction (Arelle), not bulk crawling; respect SEC fair-access limits; `edgartools` stays for bulk only |
| Don't wrap Arelle in my own abstraction | PART 3: functions at the boundary, Arelle's own `ModelXbrl`/`ModelFact` types, ONE flat derived record, no mapping table |
| Arelle does not give point-in-time | PART 4 Step 5: `available_at` stays in our code, sits AFTER Arelle output, with a negative control |
| Migration sprawl into the other 24 markets | PART 4 Step 6: one market per PR, each with its own plan and fixture; `eu_esef`/`kr_dart`/`ch_six` explicitly out of scope here |
| Ledger rewritten | PART 5: no row deleted, a `Superseded by Arelle` section + `**SUPERSEDED by Arelle ingestion — commit `<sha>`**` per row |

---

## PART 7 — The one prerequisite this plan cannot supply [V]

**A pinned filing fixture is a network artifact.** This laptop has no `arelle-release`, no
`edgartools`, and cannot hold the full suite (clause 16: the suite is verified on GitHub
Actions). Step 1 needs an operator-provided or CI-provided frozen filing (the Inline XBRL
document plus its taxonomy packages). Until that exists, **Steps 0 and 2 can run on CI
only**, and Step 3's diff cannot be produced locally.

**Reopen condition:** a committed fixture under `tests/fixtures/` for one AAPL 10-Q
accession number. Then Step 1's gate runs first, and the rest follows in order.

---

## PART 8 — What is NOT claimed by this plan

* **No code has changed.** This is a plan document only (clause 7 allows nothing else
  before it exists).
* **No behaviour is claimed.** The 665-line count and the function spans are measured on the
  current file; the "delete" column is a proposal, not a result.
* **No severity is claimed** for the absent EFM validation — it is an absent capability, not
  a demonstrated failure.
* **The other XBRL markets are not scoped.** They are named so the next plan can pick one.
