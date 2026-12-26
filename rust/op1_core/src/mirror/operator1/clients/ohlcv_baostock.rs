//! MIRROR of `operator1/clients/ohlcv_baostock.py`.
//! China OHLCV provider using baostock.
//! 
//! Primary OHLCV source for Chinese market (SSE/SZSE).
//! Fallback: yfinance with .SS/.SZ suffix.
//! 
//! No API key required. Works globally (no geo-blocking).
//! Provides richer data than yfinance: turnover rate, percent change, amount.
//! Package: baostock (pip install baostock)
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Convert a plain ticker like '600519' to baostock format 'sh.600519'.
/// python: def _to_baostock_code(ticker)
pub fn r__to_baostock_code() -> pyo3::PyResult<()> { todo!("port operator1/clients/ohlcv_baostock.py::_to_baostock_code") }

/// Fetch Chinese OHLCV via baostock.
/// python: def fetch_ohlcv_baostock(ticker, years)
pub fn r_fetch_ohlcv_baostock() -> pyo3::PyResult<()> { todo!("port operator1/clients/ohlcv_baostock.py::fetch_ohlcv_baostock") }

