//! MIRROR of `tests/test_mixed_period_statements.py`.
//! R93: mixed annual/quarterly statements must be normalised, not summed blindly.
//! 
//! The SEC fetch path pulls 10-K (annual) and 10-Q (quarterly) filings into ONE frame.
//! `pivot_to_canonical_wide` used to drop the `period_type` that distinguished them, so
//! `extract_quarterly_series` summed a year with a quarter. Measured on the real AAPL
//! fixture: a 4-row revenue "TTM" summed to **843B** against a real annual ~400B, and the
//! DCF produced an intrinsic value **6.5x** the market price.
//! 
//! Every test below fails against the pre-fix code.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// 8 uniform quarters in which 2 rows carry ANNUAL magnitudes.
/// python: def _mixed_frame()
pub fn r__mixed_frame() -> pyo3::PyResult<()> { todo!("port tests/test_mixed_period_statements.py::_mixed_frame") }

/// An annual row divided by 4 must shrink the 4-period sum by ~3/4 of its excess.
/// python: def test_annual_flow_rows_are_normalised_to_a_quarterly_basis()
pub fn r_test_annual_flow_rows_are_normalised_to_a_quarterly_basis() -> pyo3::PyResult<()> { todo!("port tests/test_mixed_period_statements.py::test_annual_flow_rows_are_normalised_to_a_quarterly_basis") }

/// `total_assets` is point-in-time: dividing it by 4 would be a NEW error.
/// python: def test_stock_columns_are_never_rescaled()
pub fn r_test_stock_columns_are_never_rescaled() -> pyo3::PyResult<()> { todo!("port tests/test_mixed_period_statements.py::test_stock_columns_are_never_rescaled") }

/// Without the annotation the helper must not guess -- it cannot infer from gaps.
/// python: def test_missing_period_type_leaves_the_series_untouched()
pub fn r_test_missing_period_type_leaves_the_series_untouched() -> pyo3::PyResult<()> { todo!("port tests/test_mixed_period_statements.py::test_missing_period_type_leaves_the_series_untouched") }

/// The loss happened in the pivot; this is the upstream half of the fix.
/// python: def test_the_pivot_preserves_period_type()
pub fn r_test_the_pivot_preserves_period_type() -> pyo3::PyResult<()> { todo!("port tests/test_mixed_period_statements.py::test_the_pivot_preserves_period_type") }

/// Measured on a real AAPL statement IF this workspace has one that is mixed.
/// python: def test_the_real_fixture_reproduces_the_defect_and_the_fix()
pub fn r_test_the_real_fixture_reproduces_the_defect_and_the_fix() -> pyo3::PyResult<()> { todo!("port tests/test_mixed_period_statements.py::test_the_real_fixture_reproduces_the_defect_and_the_fix") }

