//! MIRROR of `operator1/clients/pit_registry.py`.
//! Global Point-in-Time (PIT) API registry.
//! 
//! Maps regions and markets to their respective free, immutable PIT data
//! sources.  The user selects a region, then picks a company from the
//! available exchange listings.
//! 
//! Supported regions (Tier 1 -- all free, immutable PIT APIs):
//! 
//!   Region          | Country      | Exchange         | Market Cap | PIT API
//!   ----------------+--------------+------------------+------------+-----------
//!   North America   | US           | NYSE/NASDAQ      | $50T       | SEC EDGAR
//!   Europe          | UK           | LSE              | $3.18T     | Companies House
//!   Europe          | EU (pan-EU)  | ESEF             | $8-9T      | ESEF/XBRL
//!   Europe          | France       | Paris/Euronext   | $3.13T     | ESEF
//!   Europe          | Germany      | Frankfurt/XETRA  | $2.04T     | ESEF
//!   Asia            | Japan        | Tokyo (JPX)      | $6.5T      | EDINET
//!   Asia            | South Korea  | KOSPI/KOSDAQ     | $2.5T      | DART
//!   Asia            | Taiwan       | TWSE/TPEX        | ~$1.2T     | MOPS
//!   South America   | Brazil       | B3               | $2.2T      | CVM
//!   South America   | Chile        | CMF              | $0.4T      | CMF API
//! 
//! Total Tier 1 coverage: $91+ trillion in market cap.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Metadata for a single supported market / exchange.
pub struct MarketInfo {
    // TODO: fields from the Python implementation
}

/// A single company entry returned by a PIT API's company list.
pub struct CompanyListing {
    // TODO: fields from the Python implementation
}

/// Metadata for a free macroeconomic data API.
pub struct MacroAPIInfo {
    // TODO: fields from the Python implementation
}

/// Return the macro API that corresponds to a given market.
/// python: def get_macro_api_for_market(market_id)
pub fn r_get_macro_api_for_market() -> pyo3::PyResult<()> { todo!("port operator1/clients/pit_registry.py::get_macro_api_for_market") }

/// Look up a macro API by its unique ID.
/// python: def get_macro_api(macro_id)
pub fn r_get_macro_api() -> pyo3::PyResult<()> { todo!("port operator1/clients/pit_registry.py::get_macro_api") }

/// Return all registered macro APIs.
/// python: def get_all_macro_apis()
pub fn r_get_all_macro_apis() -> pyo3::PyResult<()> { todo!("port operator1/clients/pit_registry.py::get_all_macro_apis") }

/// Return a sorted list of unique region names.
/// python: def get_regions()
pub fn r_get_regions() -> pyo3::PyResult<()> { todo!("port operator1/clients/pit_registry.py::get_regions") }

/// Return all markets belonging to *region*, sorted by market_id.
/// python: def get_markets_by_region(region)
pub fn r_get_markets_by_region() -> pyo3::PyResult<()> { todo!("port operator1/clients/pit_registry.py::get_markets_by_region") }

/// Look up a market by its unique ID.
/// python: def get_market(market_id)
pub fn r_get_market() -> pyo3::PyResult<()> { todo!("port operator1/clients/pit_registry.py::get_market") }

/// Return all registered markets, sorted by tier then market cap desc.
/// python: def get_all_markets()
pub fn r_get_all_markets() -> pyo3::PyResult<()> { todo!("port operator1/clients/pit_registry.py::get_all_markets") }

/// Return only Tier 1 (launch-ready) markets.
/// python: def get_tier1_markets()
pub fn r_get_tier1_markets() -> pyo3::PyResult<()> { todo!("port operator1/clients/pit_registry.py::get_tier1_markets") }

/// Build compact market list for LLM entity discovery prompt.
/// python: def get_market_summary_for_llm()
pub fn r_get_market_summary_for_llm() -> pyo3::PyResult<()> { todo!("port operator1/clients/pit_registry.py::get_market_summary_for_llm") }

/// Build a human-readable menu of regions for CLI display.
/// python: def format_region_menu()
pub fn r_format_region_menu() -> pyo3::PyResult<()> { todo!("port operator1/clients/pit_registry.py::format_region_menu") }

/// Build a human-readable menu of markets within a region.
/// python: def format_market_menu(region)
pub fn r_format_market_menu() -> pyo3::PyResult<()> { todo!("port operator1/clients/pit_registry.py::format_market_menu") }

