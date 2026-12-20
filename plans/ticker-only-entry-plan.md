# Ticker-only company entry: resolve market (and country) from the ticker

**Status:** plan (research + comparison + listing + ripple). **Not yet implemented.**
**Rule basis:** standing rules 6–8 — donor research at source, a donor-vs-ours comparison, a
listing, and this plan, before code moves.
**Request:** the user enters **only a ticker**; the tool resolves the company *and its country*
from an open-source dataset, instead of the current `--market` + `--company` pair.

## PART 0 — Where we are today (read from code, not assumed)

`main.py` requires two inputs and the market gates everything downstream:

| today | evidence |
|---|---|
| `--market` (default `""`) | `main.py:408-416` |
| `--company` (default `""`) | `main.py:417-422` |
| no market given → **interactive region/market menu** | `main.py:697-701` |
| market validated against `MARKETS`, then `market_info` supplies `country`/`country_code`/`exchange` | `main.py:704-716` |
| `company_id = args.company`, then `pit_client.search_company(...)` | `main.py:739-743` |
| country reaches the profile **from the caller's market**, never from data | `yfinance_backed.py:75` (`"country": country_code`) |

So today the *user* is the source of truth for country. The request moves that to a dataset.

## PART 1 — Donor / dataset research, read at source

**The dataset: `Tejashv-dev/AllStocks`** (the only community dataset found that ships a usable
ticker→exchange table). Fetched and parsed, not taken on trust:

| property | measured |
|---|---|
| file | `stocks.csv`, **1,067,914 bytes** |
| rows | **24,144** |
| columns | `Base Symbol`, `YF Suffix`, `Company Name`, `Exchange` |
| distinct `Exchange` values | **62**, but many are vendor codes (`PCX`, `NYQ`, `BTS`, `ASE`, `NGM`, `NCM`, `NMS` = all US; `KOSPI`/`KOSDAQ` = KR) |
| distinct `YF Suffix` values | **44** — this is the column that carries the market signal |
| licence / maintenance | a single-contributor CSV dump, **not** a maintained package |

**Key structural insight (this is what makes the task tractable):** the `Exchange` column is noisy
vendor jargon, but `YF Suffix` is a **stable, closed vocabulary that maps 1:1 onto our
`MARKETS` registry** (`.T`→JP, `.KS`/`.KQ`→KR, `.L`→GB, `.SW`→CH, `.AX`→AU, …). Our registry
already knows each market's `country_code` (`pit_registry.MarketInfo`), so the composition is:

```
ticker --(AllStocks: Base Symbol -> YF Suffix)--> suffix
       --(suffix -> market_id table)--> market_id
       --(MARKETS[market_id].country_code)--> country
```

**Measured coverage of that composition** using a 30-entry suffix map against our 25 markets:

| metric | value |
|---|---|
| rows covered by a known suffix | **23,676 of 24,144** |
| coverage | **98.1%** |
| uncovered | **468** rows across 14 odd suffixes (`-SM.NS`, `.XC`, `.W`, `.U`, `.R`, `.A`, `.B`, `.C`, …) |

## PART 2 — Comparison: three ways to get the country

| approach | how | strength | weakness | class |
|---|---|---|---|---|
| **A. yfinance `info["country"]`** (already a dependency) | one network call per ticker; verified live: `AAPL→United States`, `7203.T→Japan`, `NESN.SW→Switzerland` | authoritative, per-company, works for **any** suffix incl. the 468 uncovered rows, no dataset to vendor | needs network + a valid live ticker; slow (one call each); fails offline | **primary, already available** |
| **B. AllStocks CSV suffix map** | offline lookup, 98.1% coverage | instant, no network, deterministic, testable | 1.9% uncovered; single-contributor dump; must be vendored | **offline fallback** |
| **C. Ask the user** (today) | `--market` | zero work | this is exactly what the request removes | **superseded** |

**Decision from the comparison:** use **A as primary, B as offline fallback, and keep `--market`
as an explicit override**. That ordering matters: A is per-company truth (a company can be listed
on a foreign exchange but domiciled elsewhere — `.HK` does not imply Hong Kong domicile), while B
infers country from *listing venue*, which is a proxy. When A succeeds it wins; when it cannot
reach the network, B prevents a hard failure; when the user knows better, `--market` still wins.
**Never silently prefer the proxy over the fact.**

## PART 3 — Listing: every file and the exact change

| file | change |
|---|---|
| `operator1/clients/ticker_resolver.py` | **new** — `resolve_ticker(ticker) -> TickerResolution` with `market_id`, `country`, `country_code`, `exchange`, `name`, `source` (one of `"yfinance"`, `"dataset"`, `"explicit"`), `confidence`. Tries yfinance `info` (network, authoritative), falls back to a suffix map, and returns `source` so a caller can tell fact from proxy. |
| `operator1/clients/ticker_suffix_map.py` | **new** — the 30-entry `YF_SUFFIX -> market_id` table, each entry annotated with the region it implies. Generated from the dataset plus `MARKETS`, human-readable, no binary data. |
| `config/ticker_suffixes.yml` | **new** — the same map as **config**, so it can be extended without a code edit (this repo already loads YAML dicts). Holds the suffix map plus the explicit *listed-venue ≠ domicile* exceptions. |
| `main.py` | `--market` becomes **optional**; when absent, `resolve_ticker(args.company)` supplies `market_id` + country. `--market` still overrides. The interactive region menu fires only when **neither** is given. Log the resolution source so a run says whether country came from fact or proxy. |
| `tests/test_ticker_resolver.py` | **new** — known-answer tests per suffix, the override rule, the offline fallback, and the "proxy never beats fact" ordering. |
| `plans/ticker-only-entry-plan.md` | this document |

**Not changed:** the 25 market clients, `MARKETS`, `yf_get_profile`'s signature, and the PIT
fetch path. The resolver only supplies the two values `main.py` already expects.

## PART 4 — Ripple analysis

1. **Does `--market` removal break scripts?** No — it becomes optional, so every existing
   invocation keeps working. A test asserts `--market` still overrides a resolved market.
2. **Does country become less reliable?** It becomes *more* reliable: today it is the user's
   assertion; with A it is the company's own metadata (with B as an offline proxy, labelled).
3. **A company listed in one country but domiciled in another** — the exact case that makes
   suffix-inference wrong. Handled by ordering (A before B) and by `source` in the result, so a
   `.HK`-listed company domiciled in the Cayman Islands reports the yfinance country, not
   "Hong Kong", and says which it used.
4. **Does this need network at import?** No — the resolver is called at runtime from `main()`;
   the suffix map is pure data. Tests run offline.
5. **What if the ticker is unknown to both?** Return a resolution with `source="unresolved"` and
   let `main.py` fall back to the interactive market menu with a clear message, rather than
   guessing.
6. **Does vendoring the CSV add 1 MB to the repo?** No — only the **30-row suffix map** is
   vendored, not the 24k-row CSV. The CSV is not a runtime dependency at all; it was the evidence
   used to derive and validate the map.
7. **Does this interact with the market registry's 25 markets?** The suffix map covers 24 of them
   (all but `eu_esef`, which is pan-EU with no single suffix — it stays reachable via `--market`).

Iteration 2 found items 3, 5, 6; iteration 3 found nothing new.

## PART 5 — Verification plan

* Known-answer: `AAPL→us_sec_edgar/US`, `7203.T→jp_jquants/JP`, `NESN.SW→ch_six/CH`,
  `005930.KS→kr_dart/KR` — each asserted against the real map.
* Ordering: with yfinance stubbed to return a *different* country than the suffix implies, the
  yfinance answer must win and `source` must be `"yfinance"`.
* Offline: with yfinance unavailable, the suffix map resolves and `source` is `"dataset"`.
* Override: an explicit `--market` beats both.
* Unresolved: an unknown suffix yields `source="unresolved"`, never a guessed country.
* Coverage: assert the vendored map still covers ≥98% of the rows it was derived from (the count
  is recorded in this plan so the number can be re-derived, not re-guessed).

## PART 6 — What will NOT be claimed

* Not a company **identity** resolver: it maps ticker→market/country, not ticker→LEI/CIK. GLEIF and
  EDGAR already own that and are untouched.
* Not authoritative for domicile when offline: the offline path infers country from **listing
  venue**, which is a proxy. The result labels it `source="dataset"` for exactly that reason.
* Not a replacement for `--market`: it removes the *requirement*, not the option.