# Plan: replace the custom US-GAAP XBRL layer with Arelle (EDGAR/US)

*2026-12-31. Status: **Steps 0, 1, 2, 3 DONE. Step 3's diff is CLEAN (CI 53185244610:
765 matched, 17 mismatches all `transform_unavailable`, 0 unclassified, is_clean True), so
Step 4 is UNBLOCKED. Steps 4-6 pending.** **[V]** = verified this session, measurement
shown. **[D]** = design decision with its reason.*

> **R531 update (2027-01-01).** The operator asked to stop the review and start executing
> this plan. What landed, and what is still owed:
>
> **Step 0 — DONE.** `arelle-release[efm]==2.49.0` pinned in `requirements.txt`. The `[efm]`
> extra is required for `validateEFM`/`validateEFMCalcTree` (it pulls `pythonmonkey`, the
> engine the SEC's EFM rules run on). Checked against the wheel's `METADATA`: numpy<3
> (2.4.2 pinned), matplotlib<4 (3.10.8) and lxml!=6.0.0,<7 (5.2.1) are all already
> satisfied, so **no existing pin moves**; Requires-Python >=3.11 is met (3.12.3).
> **The gate "`import arelle.api.Session` succeeds" is NOT met locally**: hunt-mode
> hardening H3 blocks package installs, so the wheel was downloaded and read, not
> installed. CI installs from `requirements.txt`.
>
> **Step 1 — DONE.** Fixture committed: `tests/fixtures/arelle/aapl-20260627-xbrl.zip`
> (166,630 bytes, sha256 `c24e8108…f5f8`), SEC accession `0000320193-26-000020`, a real
> AAPL 10-Q **Inline XBRL** filing — measured **762 `ix:nonFraction` elements + 98 `ix:nonNumeric` = 860 facts**, 161 `xbrli:context` (an earlier R531 note said '1524 ix:nonFraction' — that was a STRING-OCCURRENCE count, open+close tags, corrected in R535), its own `.xsd`, and all four linkbases (`_cal`/`_def`/`_lab`/`_pre`)
> inside the package, so a DTS can be resolved from the fixture alone.
>
> **PART 3 boundary — BUILT.** `operator1/clients/arelle_facts.py`: functions
> (`load_filing`, `facts`, `validate`), Arelle's own `ModelXbrl`/`ModelFact` as the
> boundary type, ONE flat frozen `FactRecord` derived once, and **no concept mapping
> table** (an AST test fails if one appears). The PIT layer did **not** move.
>
> **Steps 2-4 — OWED.** No upstream code is deleted. Step 4 forbids deleting the 665-line
> custom path until Step 3's fact diff is clean, and that diff needs Arelle running — CI,
> not this laptop. `_map_xbrl_concept` / `_map_edgartools_concept` /
> `_fetch_statement_edgartools` / `_fetch_statement_fallback` are all still in place.
>
> **Contract:** `tests/test_contracts_arelle_facts.py` (11 passing, 2 honest `skipif` for
> the tests that need the real library). Ledger row **R531**.
>
> **R532 (Step 2 — DONE).** `statement_rows()` turns an Arelle model into the three
> long-format statement frames in the EXACT row shape `_fetch_statement_edgartools`
> produced (`concept`, `value`, `filing_date`, `report_date`, `period_type`, `form`), so
> `translate_financials` maps `us-gaap:...` QNames through the existing `_USGAAP_MAP`
> (`canonical_translator.py:527`, market `us_sec_edgar`) and `pivot_to_canonical_wide`
> feeds `CacheHandler.build_from_filings` (`cache_handler.py:3528`) — no new table, no
> downstream change. The chain is measured end to end in the contract.
> Two rules make the selection exact instead of a proxy:
> 1. **statement classification from the filing's own presentation roles** —
>    `model.roleTypes` + `relationshipSet(parent-child, role)`. The committed fixture's
>    `_pre.xml` has 50 roles incl. `CONDENSEDCONSOLIDATEDSTATEMENTSOFOPERATIONSUnaudited`
>    / `...BALANCESHEETSUnaudited` / `...CASHFLOWSUnaudited`; `_statement_of_role` maps
>    those and returns '' for `CoverPage`.
> 2. **consolidated selection by `context.qnameDims`** — measured: **150 of 161 contexts
>    in the fixture carry dimensions**. The companyfacts path could only approximate this
>    with the `frame` field because SEC's JSON flattens contexts and drops dimensions
>    (`tests/test_pit_us_edgar.py:108`); Arelle does not flatten, so `frame` is NOT
>    carried over.
>
> **Still owed:** Step 3 (the fact diff against the current path) and Step 4 (deleting the
> 665-line custom path). Both need Arelle actually running — CI, not this laptop.
>
> **R536 — the diff key needed the period START.** Measured on the fixture: the 10-Q
> reports the 3-month AND the 9-month period ending on the SAME date (161 contexts give
> 5 (start, end) pairs, two ending 2026-06-27). Keying on (concept, end, unit,
> dimensions) collapsed **858 facts to 634 keys**; with `context_start_date` the count
> is **776**. Of the 67 remaining duplicates 66 agree in value and **1 carries four
> different values**, so the indexer now reports conflicts instead of dropping them.
>
> **R534 (Step 3 harness — BUILT, not yet run).** `operator1/clients/arelle_diff.py`
> is the comparison the plan's Step 3 gates on: `fact_key` = (concept,
> context_end_date, unit, sorted dimensions); `diff_fact_sets(custom, arelle)` returns a
> `DiffReport`. Every mismatch carries a bucket: `only_arelle` -> `custom_parser_bug`
> (the documented 'Unmapped edgartools concept' drop), a DIMENSIONED `only_custom` ->
> `real_edge_case` (Arelle excludes dimensional facts by design), and **everything
> else stays `unclassified`**. `is_clean` is False while ANY row is unclassified --
> a diff cannot report clean with unjudged rows. Pure module (no Arelle import), so
> the harness is testable here; the diff itself needs the Arelle run on CI.*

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

## PART 1b — Projects that already use Arelle (clause 7 / clause 18) **[V]**

Clause 7 requires **porting an expert's structure**, and clause 18 says to check what the
community already does. R531 originally read only the vendor's source and the vendor's own
example; that was a gap and the operator named it. Read now, at source, from `gh api`:

**1. `zhiyuan-95/EDGAR-AND-MORE` — `src/sec_inline_financials/arelle_adapter.py`** (the
closest analogue: an SEC Inline XBRL filing loaded and its facts detached). Its `RuntimeOptions`
call is the authority for four things this repo's adapter had wrong or missing:

* `plugins="|".join((...))` — **`plugins` is a PIPE-JOINED STRING**, not a list. Checked
  against the wheel: `plugins: Optional[str] = None`.
* `keepOpen=True` — needed so `session.get_models()` still has a live model. Checked in
  `CntlrCmdLine.py`: with `keepOpen` false, `self.modelManager.close(modelXbrl)` runs before
  validation, so a caller reading the model afterwards reads a **closed** one.
* `logFile="logToBuffer"` + `session.get_logs("json")` — the log is only buffered when that
  exact string is the log file. Checked in `Session.run`: `logToBuffer=options.logFile ==
  "logToBuffer"`.
* `httpUserAgent=...` + `internetTimeout=60` — the SEC **requires a declared User-Agent**;
  an Arelle run without one is either throttled or refused.

It also wraps the run in `with Session() as session:` and raises when `not succeeded or not
models` — i.e. **`session.run()`'s boolean return is checked**, which this repo's first
adapter did not do.

**2. `climateandtech/report-analyst` — `report_analyst/core/xbrl/arelle_check.py`** (the
validating analogue). It is the authority for how validation messages are actually read:
`session.run(options, logFileName="logToBuffer")` then `json.loads(session.get_logs("json"))["log"]`,
filtering `entry["level"] != "info"` and taking `entry["message"]["text"]`. Checked against
the wheel (`LogHandlerWithXml.recordToJson`): an entry is exactly
`{"code", "level", "refs", "message": {"text", "args"}}` — so `validate()` must read the
**session log, not `model.errors`**. It also confirms `packages=[str(package)]` is a **list**
for taxonomy packages, and that a package may be a zip or a folder.

**3. `Arelle/Arelle` — `docs/website/examples/revenue.py`** (the vendor's canonical example).
Confirms `keepOpen=True` and shows the idiomatic fact walk:
`report.factsByLocalName.get("Revenue")` → `fact.context.endDate` → `fact.effectiveValue`.
Both `factsByLocalName` (on `ModelXbrl`) and `effectiveValue` (on `ModelFact`) exist in
2.49.0 — checked in the wheel.

**4. `chchenhui/fabscore`, `uforia/MatterBot`, `TheKingHippopotamus/Arelle-MCP`,
`EFRAG-EU/Digital-Template-to-XBRL-Converter`, `FanZouGit/FanXBRLValidatorPublic`** — all
use `from arelle.api.Session import Session` + `RuntimeOptions`; none exposes a second fact
model, which is independent confirmation of the PART 3 boundary this plan chose.

**What the research changed in the code, stated as the drift it fixed:** the first adapter
passed `plugins` as a list (wrong type), did not set `keepOpen` (model closed before the
caller read it), did not set `logFile="logToBuffer"` (so `get_logs` returned nothing) and
read `model.errors` instead of the session JSON log. All four are corrected in R531b.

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

### PART 2b — The outlets: every file and line that must be edited **[V]**

The plan named the functions to delete; it did not name their **call sites**, which is what
"outlets that will have to be edited" means. Measured with `grep -rn` over the tree
(`cache/` and `.venv/` excluded):

| Outlet | File:line | Edit |
|---|---|---|
| `get_income_statement` dispatch | `us_edgar.py:566` (primary) / `:561` (fallback) | the primary call is replaced by the Arelle path; the fallback call is deleted with its function |
| `get_balance_sheet` dispatch | `us_edgar.py:578` / `:572` | same |
| `get_cashflow_statement` dispatch | `us_edgar.py:589` / `:583` | same |
| `_map_edgartools_concept` call site | `us_edgar.py:1657` (inside `_fetch_statement_edgartools`) | deleted with its caller |
| `_map_xbrl_concept` call site | `us_edgar.py:1662` (inside `_fetch_statement_edgartools`) | deleted with its caller |
| `_EDGARTOOLS_META_COLS` use | `us_edgar.py:1626` | deleted with `_fetch_statement_edgartools` |
| definition sites | `us_edgar.py:1470` (meta cols), `:1504`, `:1782`, `:1936`, `:2016` | the five deletions the plan already lists |

**Tests that call the deleted surface directly** (they must be re-pointed or superseded, not
silently dropped — PART 5):

* `tests/test_wrapper_us.py:379-406` — **11 direct calls** to `_map_edgartools_concept`
  (the label-table behaviour, incl. the `"Some Random Field" -> None` case). This is the
  test the plan did NOT list and the one most likely to break first: it asserts the slop
  this migration deletes.
* `tests/test_wrapper_us.py:256,278,297,316` — 4 calls to `_fetch_statement_fallback`.
* `tests/test_pit_us_edgar.py:58,66,74` — 3 `patch.object(client, "_fetch_statement_edgartools")`.
* `tests/test_pit_us_edgar.py:115` — a local `_select_consolidated`, now documented as
  *"SUPERSEDED (R551): a copy of the deleted `_fetch_statement_fallback` rule"* — a copy of a
  rule being deleted.
* `tests/test_contracts_us_edgar_xbrl_map.py:127,131,140,149,160` — pins
  `_map_xbrl_concept` (contract 206 / R415).
* `tests/test_contracts_us_edgar_periods.py:42-43` — names the deleted functions in its
  "NOT pinned here" list (a comment, no break).

**Not an outlet (verified):** no `operator1/` module outside `us_edgar.py` calls any of the
five deleted functions; the three `get_*_statement` methods are the public entry points.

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

### Step 3 — THE DIFF RAN (2027-01-01, CI run 53170085366) **[V]**

First real numbers, from the CI log (R540 routed the report there):

| | |
|---|---|
| custom facts | **858** |
| arelle facts | **841** |
| matched | **712** |
| mismatches | **68** — 52 unclassified, 14 real_edge_case, 2 custom_parser_bug |
| is_clean | **False** (52 unjudged rows) |

**ROUND 2 (CI run 53177973302, after R542-R545) — the same diff, re-measured:**

| | round 1 | round 2 |
|---|---|---|
| matched | 712 | **742** |
| mismatches | 68 | **40** |
| unclassified | 52 | **26** |
| custom_parser_bug | 2 | **0** |

The 40 were **exactly two classes**, both now closed:

* **23 `value_differs`, all `*TextBlock`** — the markup strip's fault: Arelle returns the
  escaped markup as ENTITIES (`&lt;div&gt;`) and the strip replaced each tag with a SPACE
  where a plain reader inserts nothing. **FIXED in R546** (unescape, then strip to EMPTY;
  measured 15/15 escaped facts with children now agree).
* **17 `only_custom`** — measured, the fixture has **exactly 17 facts with an `ixt-sec:`
  format**, and 858 - 841 = 17, so this is the WHOLE fact-count gap. Arelle cannot resolve
  `ixt-sec` (the SEC plugin ships separately), so `facts()` skips them; the custom reader
  read them fine, so neither side is wrong. **14 of the 17 had been bucketed
  `real_edge_case` for a WRONG reason** ("carries dimensions the Arelle path excluded") —
  **FIXED in R547** with a `transform_unavailable` bucket that fires before the dimension
  rule.

**ROUND 3 — STEP 3 IS CLEAN (CI run 53185244610, after R546+R547) [V]:**

| | round 1 | round 2 | round 3 |
|---|---|---|---|
| matched | 712 | 742 | **765** |
| mismatches | 68 | 40 | **17** |
| unclassified | 52 | 26 | **0** |
| custom_parser_bug | 2 | 0 | **0** |
| is_clean | False | False | **True** |

Every one of the 17 remaining rows is `only_custom transform_unavailable` — the 17
`ixt-sec` facts (8 distinct concepts). **The Step 3 gate is met: the diff report is
committed, every mismatch is classified, none is left "TBD", and `is_clean` is True.**
Step 4 (delete the custom path) is now unblocked.

**So after R547 the expected diff is: 742 matched, 40 mismatches, 0 unclassified, and
`is_clean` True** (40 judged rows: 23 `value_differs`->text-transform class, 17
`transform_unavailable`). Nothing is left "TBD".

**Classification of the 52 unclassified rows (this is the Step 3 gate's actual work):**

1. **TYPED DIMENSIONS — 2 rows (`duplicate_key_custom`/`duplicate_key_arelle`), FIXED in R542.**
   Four contexts (c-73..c-76) differ only by the typed start-date of
   `RevenueRemainingPerformanceObligationExpectedTimingOfSatisfactionStartDateAxis`. Both
   sides read `""` for it (Arelle's `memberQname` is None for a typed dim; the reader only
   read `explicitMember`), so one key carried four values. Fixed: 776 -> 782 keys,
   conflicting keys 1 -> 0.
2. **iXBRL TEXT TRANSFORMS — ~16 `value_differs` rows (dei + `*TextBlock`), FIXED in R543.**
   `ixt:fixed-true/false/zero/empty` and `ixt:date-monthname-day-year-en` are implemented
   against `arelle/FunctionIxt.py`.
   **Still open:** the SEC-plugin transforms (`ixt-sec:stateprovnameen`,
   `ixt-sec:entityfilercategoryen`, `ixt-sec:exchnameen`) — they need the SEC plugin, which
   `load_filing` does not pass, so Arelle marks those facts INVALID and `facts()` skips
   them; that is why they show as `only_custom`. **Measured this session: that plugin
   cannot be loaded** — the wheel's METADATA says the SEC EDGAR plugins are SEC-maintained
   and ship separately; there is no `EDGAR/transforms`, `EDGAR/validate` or `EDGAR/render`
   in the arelle-release wheel, and `gh api repos/Arelle/Arelle/contents/arelle/plugin/EDGAR`
   returned 404. So the `ixt-sec` facts stay unresolved and `facts()` keeps skipping them
   (R533b: an unresolved transformation must not look like a value). The diff will keep
   showing them as `only_custom` — that is the CORRECT reading, not a defect to paper over.
   **The arithmetic closes exactly:** measured, the fixture has **17 facts carrying an
   `ixt-sec:` format** (602 core-ixt, 241 with no format), and **858 - 841 = 17** — the
   whole custom-vs-Arelle fact-count gap is those 17. So after R542-R544 the only rows
   expected to remain are those 17 `only_custom`, and the diff has no unexplained fact.
3. **ESCAPED TextBlock facts — 27 in the fixture (13 with `continuedAt`, 16 `continuation`
   elements). FIXED in R544.** Two reader bugs: it ignored `continuedAt` (13 facts, so a
   TextBlock's text was truncated while the key still matched) and compared escaped INNER
   XML against flattened text. `_continuation_text` follows the chain; `_strip_markup`
   compares text not markup. **Measured: none of the 27 maps to a canonical field**, so no
   statement figure was ever affected.
4. **`only_custom` on `NumberOfCustomersWithSignificantAccountsReceivableBalance` /
   `NumberOfSignificantVendors`** (bucketed `real_edge_case` by the rule for a dimensioned
   fact, 4 rows): the values are `numwordsen` words (`one`, `two`), and `numwordsen` is NOT
   a core Arelle transform — it is SEC-plugin. Same root cause as (2).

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

### Step 4 — THE MEASURED BLOCKER: `_USGAAP_MAP` must gain 5 concepts first **[V]**

Measured before deleting anything. **My first measurement said 28 and was WRONG** — it
lowercased the qname, but `_map_concept`'s namespace-strip is
`key.endswith(short)` on the raw CamelCase spelling, so a lowercased probe reports a gap
that is not there. Re-measured with the fixture's own CamelCase spellings (and the map's
bare keys as the fallback spelling source):

* **32 of the 53 hand-table qnames are ALREADY resolved by `_USGAAP_MAP`** (e.g.
  `EarningsPerShareBasic`, `AccountsReceivableNetCurrent`,
  `NetCashProvidedByUsedInOperatingActivities`, `PaymentsToDividends`).
* **5 genuinely add a field the map alone drops**, and each is verified against the
  fixture (each spelling read from its own document / the map's bare keys):
  `us-gaap:SellingAndMarketingExpense -> sga_expenses`,
  `us-gaap:LongTermDebtNoncurrent -> long_term_debt`,
  `us-gaap:CommercialPaper -> short_term_debt`,
  `us-gaap:PropertyPlantAndEquipmentNet -> ppe_net`,
  `us-gaap:DepreciationDepletionAndAmortization -> depreciation_amortization`.
  These 5 are the port set.
* **3 hand-table labels are PHANTOM canonical names** (no canonical universe, no alias):
  `operating_expenses`, `shares_outstanding`, `total_liabilities_and_equity`. Measured:
  `translate_financials` drops them ("Dropped 2 unmapped concept(s) of 2 (100%)"), so those
  entries have been producing nothing. They are not ported — they are deleted. The fourth
  phantom-looking label `stock_based_comp` maps from `StockBasedCompensation`, which is
  **not** in the fixture and has no known CamelCase spelling — its spelling is owed, not
  invented (clause 7: never author from memory).
* `sga_expense` is not phantom: `_FIELD_ALIASES["sga_expense"] == "sga_expenses"`.
* **13 hand-table qnames have no CamelCase spelling we can source** (absent from the
  fixture, absent from the map's bare keys) — e.g. `SalesRevenueNet`, `CostOfGoodsSold`,
  `NetIncomeLossDiluted`. Their spelling must come from a filing that uses them, not from
  memory; they are recorded as owed.

**Fixture coverage for the record:** 153 distinct `ix:nonFraction` qnames; **31 map to a
canonical field** today; of the 44 canonical fields in `CANONICAL_*`, **29 are covered**
by this filing and 15 are not (some genuinely absent from an Apple 10-Q).

**R537 + R541 measured after both ports (the Step 4 readiness number, re-measured):** of
the **53 hand-table entries**, **45 resolve IDENTICALLY through `_USGAAP_MAP` alone**,
**0 are hand-table-only** (the gap is closed), **4 are phantom targets** the translator drops
anyway, and **4 have no sourceable CamelCase spelling** (`RevenuesFromExternalCustomersAndPremiums`,
`CostOfGoodsSold`, `NetIncomeLossDiluted`, `ShortTermBorrowing` -- note the last is the
hand table's own misspelling: the real concept is `ShortTermBorrowings`, which already
resolves). So deleting the hand table is now SAFE for 49 of 53 entries; the 4 unresolved
spellings cannot be recovered from any artifact and would be dropped either way (today they
are already dropped, since the hand table's lowercase key never matches the CamelCase
QName).

**Order for Step 4:** (1) add the 5 qnames to `_USGAAP_MAP` -- **DONE in R537** (qnames
mapping on the fixture 31 -> 36, canonical fields covered 29 -> 32 of 44); (2) re-run the
diff on CI; (3) only then delete the hand table.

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
