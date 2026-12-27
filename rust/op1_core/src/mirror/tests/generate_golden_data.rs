//! MIRROR of `tests/generate_golden_data.py`.
//! Generate frozen AAPL test fixtures from live pipeline.
//! 
//! Run: python tests/generate_golden_data.py
//! Requires: EDGAR_IDENTITY env var (SEC email) + internet.
//! Run manually when test data needs refreshing (rarely).
//! 
//! Produces:
//!   tests/fixtures/aapl_cache.parquet
//!   tests/fixtures/aapl_income.parquet
//!   tests/fixtures/aapl_balance.parquet
//!   tests/fixtures/aapl_cashflow.parquet
//!   tests/fixtures/aapl_profile.json
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def main()
pub fn r_main() -> pyo3::PyResult<()> { todo!("port tests/generate_golden_data.py::main") }

