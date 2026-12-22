//! MIRROR of `operator1/clients/ticker_resolver.py`.
//! Resolve a bare ticker to a market and country, so the user only types the ticker.
//! 
//! Why this exists
//! ---------------
//! `main.py` used to require `--market` **and** `--company`, and the market was the only source of
//! the country used throughout the pipeline (`yfinance_backed.yf_get_profile` writes
//! `"country": country_code` straight from the caller's market). So the *user* was the source of
//! truth for country. This module derives it from the ticker instead, and — crucially — records
//! *which* source it used.
//! 
//! The two sources, and why the order matters
//! ------------------------------------------
//! 1. **`yfinance`** (`info["country"]`): per-company and authoritative. Verified live during
//!    planning: `AAPL -> United States`, `7203.T -> Japan`, `NESN.SW -> Switzerland`.
//! 2. **`dataset`** (the suffix map in `config/ticker_suffixes.yml`): offline, derived from the
//!    community dataset `Tejashv-dev/AllStocks` (24,144 rows, 98.1% covered by the map). It infers
//!    the country from the **listing venue**, which is a *proxy*: a company can be listed on one
//!    exchange and domiciled elsewhere.
//! 
//! Because (2) is a proxy and (1) is a fact, `yfinance` always wins when it is reachable, and the
//! result carries `source` so a caller (and a report reader) can tell the two apart. A proxy must
//! never silently outrank a fact.
//! 
//! Nothing here guesses. A ticker neither source can place returns `source="unresolved"`, and the
//! caller falls back to asking — which is the behaviour the old code had unconditionally.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// What a ticker resolved to, and how confidently.
pub struct TickerResolution {
    // TODO: fields from the Python implementation
}

impl TickerResolution {
    /// python: def resolved(self)
    pub fn r_resolved(&self) -> pyo3::PyResult<()> { todo!("port operator1/clients/ticker_resolver.py::TickerResolution.resolved") }
    /// python: def as_dict(self)
    pub fn r_as_dict(&self) -> pyo3::PyResult<()> { todo!("port operator1/clients/ticker_resolver.py::TickerResolution.as_dict") }
}

/// Load the suffix -> market map from config, tolerating a missing/broken file.
/// python: def load_suffix_map()
pub fn r_load_suffix_map() -> pyo3::PyResult<()> { todo!("port operator1/clients/ticker_resolver.py::load_suffix_map") }

/// The suffixes the config map actually knows, ignoring the two US spellings.
/// python: def _KNOWN_SUFFIXES()
pub fn r__KNOWN_SUFFIXES() -> pyo3::PyResult<()> { todo!("port operator1/clients/ticker_resolver.py::_KNOWN_SUFFIXES") }

/// Split `7203.T` into `("7203", ".T")`; a bare `AAPL` gives `("AAPL", "")`.
/// python: def split_suffix(ticker)
pub fn r_split_suffix() -> pyo3::PyResult<()> { todo!("port operator1/clients/ticker_resolver.py::split_suffix") }

/// (country, country_code, exchange) for a market id, or empty strings.
/// python: def _from_market_registry(market_id)
pub fn r__from_market_registry() -> pyo3::PyResult<()> { todo!("port operator1/clients/ticker_resolver.py::_from_market_registry") }

/// Ask yfinance for the company's own country. Returns None when unavailable.
/// python: def _try_yfinance(ticker)
pub fn r__try_yfinance() -> pyo3::PyResult<()> { todo!("port operator1/clients/ticker_resolver.py::_try_yfinance") }

/// Resolve a ticker to a market and country.
/// python: def resolve_ticker(ticker, market_override, allow_network)
pub fn r_resolve_ticker() -> pyo3::PyResult<()> { todo!("port operator1/clients/ticker_resolver.py::resolve_ticker") }

