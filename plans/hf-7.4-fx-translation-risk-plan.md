# Wire HF method 7.4 — FX Translation Risk

*Opened 2026-12-17 under standing rule 13: a ledger row that ends at "deliberately not
patched" is not an endpoint. This records the three allowed outcomes and which one this is.*

## Status: (c) RETHINK — shape-limited, not data-blocked, and not a coding task yet

## What 7.4 was supposed to do

Report the effect on the company's economics of a move in the USD, i.e. how much of the
business is earned in currencies other than the reporting one. The method needs two inputs:

1. **Per-region revenue shares** — how much of revenue comes from each geography.
2. **An FX rate series per region** — so a "per 10% USD move" figure can be computed.

## Measured prerequisites (not asserted from memory)

| input | state | evidence |
|---|---|---|
| per-region revenue shares | **EXISTS and reaches the pipeline** | `extract_segment_data()` returns `geo_segments: dict[str, float]` (`us_edgar.py:782`, `eu_esef_wrapper.py:1248`); `main.py:2660` reads `_seg_result.get("geo_segments", {})` and `:2669` passes it to `compute_geographic_metrics`, which computes `geo_hhi` from it (`product_metrics.py:478`) |
| per-region FX rates | **PARTIAL — 7 countries via one client** | `macro_fredapi._FRED_COUNTRY_SERIES` covers **AU, CA, CN, HK, IN, SG, ZA**; plus `macro_estat` JP (`DEXJPUS`), `macro_ons` GB (`DEXUSUK`), `macro_bcch` CL (`DEXCHUS` — a **CNY** series despite the `CLP/USD` comment), ECB `EXR` via `macro_sdmx` for the eurozone |
| the mapping between them | **MISSING — this is the real blocker** | `geo_segments` keys are **free text from filing prose** (`fuzzy_pdf_parser.py:2405` `geo_segments[name] = abs(value)`), e.g. "EMEA", "rest of world", "Greater China". Nothing maps those strings to an ISO-2 code, so no FX series can be joined to them |

## The shape problem, stated precisely

`geo_segments` is keyed by whatever the filing said, and the FX series are keyed by ISO-2
country. A join needs a mapping that does not exist, and an aggregate like "EMEA" has **no
single currency** anyway. Any implementation must therefore:

* report a **coverage fraction** (what share of revenue could be attributed to a currency),
  rather than silently dropping the unmapped remainder — the same discipline R93 applied to
  period_type; and
* refuse to produce a number when coverage is too low, instead of publishing one that looks
  measured.

`_series_to_yearly_df` also resamples macro data to **annual** (`resample("YE")`), so any
figure is coarse — that is acceptable if stated, not if hidden.

## Donor requirement (rule 7)

7.4 is a translation-exposure calculation rather than a fitted model. Before implementation
its arithmetic — and specifically the definition of "exposure" — must be taken from a cited
source rather than invented, as rules 6–8 require. No donor has been read at source for this
yet, so **implementation is blocked on that read**, and this plan records the block rather
than proceeding to write a formula from a paper citation.

## Outcome recorded under rule 13

Neither (a) a fix nor (b) a new function is available yet: the missing piece is a
text→ISO-2 mapping plus a donor-read arithmetic definition. Writing either from invention is
what rule 7 forbids. **Outcome (c): the rethink is written here** — 7.4 is not "blocked on
data" (R45 said that, R47 corrected it) but **shape-limited**, and the shape is the mapping.
