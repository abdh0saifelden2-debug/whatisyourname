//! MIRROR of `tests/conftest.py`.
//! Session-scoped fixtures for integration testing.
//! 
//! Expensive computations (FH scoring, survival detection) run once per
//! pytest session via session-scoped fixtures and are reused across all
//! integration test files.
//! 
//! Golden AAPL data is loaded from frozen parquet fixtures in tests/fixtures/.
//! If fixtures don't exist, tests that depend on them are skipped.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Load expected output ranges from YAML config.
/// python: def _load_expected_ranges()
pub fn r__load_expected_ranges() -> pyo3::PyResult<()> { todo!("port tests/conftest.py::_load_expected_ranges") }

/// Build a minimal synthetic daily cache for degradation tests.
/// python: def synthetic_cache()
pub fn r_synthetic_cache() -> pyo3::PyResult<()> { todo!("port tests/conftest.py::synthetic_cache") }

/// Frozen AAPL daily cache after L1 feature engineering.
/// python: def aapl_cache()
pub fn r_aapl_cache() -> pyo3::PyResult<()> { todo!("port tests/conftest.py::aapl_cache") }

/// Frozen AAPL raw statement DataFrames.
/// python: def aapl_statements()
pub fn r_aapl_statements() -> pyo3::PyResult<()> { todo!("port tests/conftest.py::aapl_statements") }

/// Frozen AAPL target profile dict.
/// python: def aapl_profile()
pub fn r_aapl_profile() -> pyo3::PyResult<()> { todo!("port tests/conftest.py::aapl_profile") }

/// python: def pytest_addoption(parser)
pub fn r_pytest_addoption() -> pyo3::PyResult<()> { todo!("port tests/conftest.py::pytest_addoption") }

/// python: def pytest_collection_modifyitems(config, items)
pub fn r_pytest_collection_modifyitems() -> pyo3::PyResult<()> { todo!("port tests/conftest.py::pytest_collection_modifyitems") }

