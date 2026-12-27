//! MIRROR of `tests/test_ticker_resolver.py`.
//! Ticker-only company entry: a bare ticker resolves to a market and a country.
//! 
//! The request
//! -----------
//! The user should type **only a ticker**. Previously `main.py` required `--market` AND `--company`,
//! and the market was the sole source of the company's country (`yfinance_backed.yf_get_profile`
//! writes `"country": country_code` straight from the caller's market) — so the *user* was the
//! source of truth for country. `operator1.clients.ticker_resolver` moves that to data.
//! 
//! The two sources, and why the ORDER is the substance of these tests
//! ------------------------------------------------------------------
//! 1. **yfinance** `info["country"]` — a fact about the company. Verified live during planning:
//!    `AAPL -> United States`, `7203.T -> Japan`, `NESN.SW -> Switzerland`.
//! 2. **The suffix map** (`config/ticker_suffixes.yml`) — offline, derived from the community dataset
//!    `Tejashv-dev/AllStocks` (24,144 rows; the map covers 23,676 = **98.1%**). It infers country
//!    from the **listing venue**, which is a *proxy*: a company can be listed in one country and
//!    domiciled in another.
//! 
//! Because (2) is a proxy and (1) is a fact, yfinance must always win when reachable, and the result
//! must say which source produced the answer. Several tests below exist purely to pin that ordering:
//! a resolver that silently preferred the cheap offline proxy would be wrong in exactly the cases
//! that matter (foreign listings, offshore domiciles) and would look correct in every sample ticker.
//! 
//! Nothing here guesses: an unplaceable ticker must come back `unresolved` so the caller can ask.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Every mapped market id must exist in the registry, or the map quietly routes nowhere.
/// python: def test_the_suffix_map_loads_and_names_real_markets()
pub fn r_test_the_suffix_map_loads_and_names_real_markets() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_the_suffix_map_loads_and_names_real_markets") }

/// The map was derived from a 24,144-row dataset and covered 98.1% of it.
/// python: def test_the_map_covers_the_measured_share_of_the_source_dataset()
pub fn r_test_the_map_covers_the_measured_share_of_the_source_dataset() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_the_map_covers_the_measured_share_of_the_source_dataset") }

/// The odd suffixes from the dataset are recorded with a reason, not silently absent.
/// python: def test_an_unmapped_suffix_is_documented_rather_than_guessed()
pub fn r_test_an_unmapped_suffix_is_documented_rather_than_guessed() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_an_unmapped_suffix_is_documented_rather_than_guessed") }

/// python: def test_split_suffix(ticker, symbol, suffix)
pub fn r_test_split_suffix() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_split_suffix") }

/// `allow_network=False` exercises the dataset path — the one that must work in CI.
/// python: def test_offline_resolution_known_answers(ticker, market_id, country_code)
pub fn r_test_offline_resolution_known_answers() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_offline_resolution_known_answers") }

/// THE load-bearing test. The suffix says Japan; the company says Switzerland.
/// python: def test_yfinance_wins_over_the_suffix_proxy(monkeypatch)
pub fn r_test_yfinance_wins_over_the_suffix_proxy() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_yfinance_wins_over_the_suffix_proxy") }

/// No network must degrade to the proxy, not to nothing.
/// python: def test_the_offline_path_is_used_when_the_network_is_unavailable(monkeypatch)
pub fn r_test_the_offline_path_is_used_when_the_network_is_unavailable() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_the_offline_path_is_used_when_the_network_is_unavailable") }

/// A caller (and a report reader) must be able to tell a fact from a proxy.
/// python: def test_the_source_is_always_reported()
pub fn r_test_the_source_is_always_reported() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_the_source_is_always_reported") }

/// python: def test_an_explicit_market_overrides_everything()
pub fn r_test_an_explicit_market_overrides_everything() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_an_explicit_market_overrides_everything") }

/// Never invent a country: the caller falls back to asking.
/// python: def test_an_unknown_ticker_is_unresolved_rather_than_guessed()
pub fn r_test_an_unknown_ticker_is_unresolved_rather_than_guessed() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_an_unknown_ticker_is_unresolved_rather_than_guessed") }

/// python: def test_an_empty_ticker_is_unresolved()
pub fn r_test_an_empty_ticker_is_unresolved() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_an_empty_ticker_is_unresolved") }

/// `.XC` is listed under `unmapped_suffixes`; it must not silently become a market.
/// python: def test_a_documented_unmapped_suffix_does_not_resolve()
pub fn r_test_a_documented_unmapped_suffix_does_not_resolve() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_a_documented_unmapped_suffix_does_not_resolve") }

/// python: def test_as_dict_exposes_the_fields_main_uses()
pub fn r_test_as_dict_exposes_the_fields_main_uses() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_as_dict_exposes_the_fields_main_uses") }

/// An empty suffix means US only when the ticker has NO suffix at all.
/// python: def test_an_unrecognised_suffix_is_not_silently_us(ticker)
pub fn r_test_an_unrecognised_suffix_is_not_silently_us() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_an_unrecognised_suffix_is_not_silently_us") }

/// The fix must not break the case it protects: a suffix-less ticker IS US.
/// python: def test_a_bare_us_ticker_still_resolves_to_us()
pub fn r_test_a_bare_us_ticker_still_resolves_to_us() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_a_bare_us_ticker_still_resolves_to_us") }

/// `BRK.B` must work even though Yahoo only knows `BRK-B`.
/// python: def test_a_dotted_class_share_is_retried_with_a_hyphen(monkeypatch)
pub fn r_test_a_dotted_class_share_is_retried_with_a_hyphen() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_a_dotted_class_share_is_retried_with_a_hyphen") }

/// The retry must not invent a country: an unknown dotted symbol stays unresolved.
/// python: def test_a_dotted_symbol_without_a_known_hyphen_form_does_not_resolve_falsely()
pub fn r_test_a_dotted_symbol_without_a_known_hyphen_form_does_not_resolve_falsely() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_a_dotted_symbol_without_a_known_hyphen_form_does_not_resolve_falsely") }

/// THE bug this test exists for.
/// python: def test_the_listing_venue_decides_the_market_not_the_domicile(monkeypatch, venue_code, domicile, expected_market)
pub fn r_test_the_listing_venue_decides_the_market_not_the_domicile() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_the_listing_venue_decides_the_market_not_the_domicile") }

/// An unfamiliar venue code must not lose the country the user asked for.
/// python: def test_an_unknown_venue_falls_back_to_domicile_without_crashing(monkeypatch)
pub fn r_test_an_unknown_venue_falls_back_to_domicile_without_crashing() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_an_unknown_venue_falls_back_to_domicile_without_crashing") }

/// `main.py` must not throw away the resolver's country.
/// python: def test_main_prefers_the_resolved_domicile_over_the_venue_country()
pub fn r_test_main_prefers_the_resolved_domicile_over_the_venue_country() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_main_prefers_the_resolved_domicile_over_the_venue_country") }

/// A report reader must be able to tell domicile from listing venue.
/// python: def test_the_domicile_is_recorded_separately_from_the_venue_country()
pub fn r_test_the_domicile_is_recorded_separately_from_the_venue_country() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_the_domicile_is_recorded_separately_from_the_venue_country") }

/// The user asked for ticker entry; `--ticker` must be accepted, not only `--company`.
/// python: def test_the_cli_offers_a_ticker_spelling()
pub fn r_test_the_cli_offers_a_ticker_spelling() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_the_cli_offers_a_ticker_spelling") }

/// The help text must lead with the ticker, since that is the supported form.
/// python: def test_both_spellings_are_documented_as_ticker_first()
pub fn r_test_both_spellings_are_documented_as_ticker_first() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_both_spellings_are_documented_as_ticker_first") }

/// BUG FOUND BY MEASUREMENT: `country` was the domicile ("China") while `country_code` was
/// python: def test_the_country_code_describes_the_domicile_not_the_venue(monkeypatch, venue_code, domicile, expected_iso2, expected_market)
pub fn r_test_the_country_code_describes_the_domicile_not_the_venue() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_the_country_code_describes_the_domicile_not_the_venue") }

/// A name we cannot map must not silently borrow the venue's ISO code.
/// python: def test_an_unknown_domicile_name_yields_an_empty_code_not_a_guess()
pub fn r_test_an_unknown_domicile_name_yields_an_empty_code_not_a_guess() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_an_unknown_domicile_name_yields_an_empty_code_not_a_guess") }

/// Enrichment is additive; a failure there must not discard what Step 2 fetched.
/// python: def test_enrichment_failure_does_not_destroy_the_profile()
pub fn r_test_enrichment_failure_does_not_destroy_the_profile() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_enrichment_failure_does_not_destroy_the_profile") }

/// A field nothing reads is the F09 defect, and this class is INVISIBLE to the repo guard.
/// python: def test_every_resolution_field_is_consumed_somewhere()
pub fn r_test_every_resolution_field_is_consumed_somewhere() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_every_resolution_field_is_consumed_somewhere") }

/// `as_dict()` serialising a field does NOT make it consumed.
/// python: def test_as_dict_is_not_the_only_thing_that_reads_a_field()
pub fn r_test_as_dict_is_not_the_only_thing_that_reads_a_field() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_as_dict_is_not_the_only_thing_that_reads_a_field") }

/// Six markets had NO suffix mapped, so a ticker could never reach them.
/// python: def test_every_market_is_ticker_reachable_or_documented()
pub fn r_test_every_market_is_ticker_reachable_or_documented() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_every_market_is_ticker_reachable_or_documented") }

/// python: def test_the_newly_reachable_markets_resolve(ticker, market_id, country_code)
pub fn r_test_the_newly_reachable_markets_resolve() -> pyo3::PyResult<()> { todo!("port tests/test_ticker_resolver.py::test_the_newly_reachable_markets_resolve") }

