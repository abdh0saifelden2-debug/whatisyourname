//! MIRROR of `tests/test_fill_safe.py`.
//! Tests for the leading-gap-safe fill helpers.
//! 
//! ``ffill().bfill()`` silently backfills a column's missing head with its first
//! later value. On the real archived cache, 27 of 342 columns have such a head --
//! ``benchmark_return_1d`` and ``sector_leader_SMH`` are first valid on the very
//! last row, ``momentum_12_1`` a year in. The tests here pin that the replacement
//! cannot do that, while being byte-identical everywhere else.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// The whole point: a head with no data must stay empty.
/// python: def test_leading_gap_is_not_filled_from_the_future()
pub fn r_test_leading_gap_is_not_filled_from_the_future() -> pyo3::PyResult<()> { todo!("port tests/test_fill_safe.py::test_leading_gap_is_not_filled_from_the_future") }

/// A hole *between* observations must still be filled, as before.
/// python: def test_mid_frame_gap_matches_the_naive_fill()
pub fn r_test_mid_frame_gap_matches_the_naive_fill() -> pyo3::PyResult<()> { todo!("port tests/test_fill_safe.py::test_mid_frame_gap_matches_the_naive_fill") }

/// A tail is covered by ffill either way.
/// python: def test_trailing_gap_matches_the_naive_fill()
pub fn r_test_trailing_gap_matches_the_naive_fill() -> pyo3::PyResult<()> { todo!("port tests/test_fill_safe.py::test_trailing_gap_matches_the_naive_fill") }

/// Nothing to fill, and nothing to invent.
/// python: def test_fully_empty_stays_empty()
pub fn r_test_fully_empty_stays_empty() -> pyo3::PyResult<()> { todo!("port tests/test_fill_safe.py::test_fully_empty_stays_empty") }

/// python: def test_all_present_is_unchanged()
pub fn r_test_all_present_is_unchanged() -> pyo3::PyResult<()> { todo!("port tests/test_fill_safe.py::test_all_present_is_unchanged") }

/// Two columns with different first values must not borrow from each other.
/// python: def test_frame_helper_respects_each_column_independently()
pub fn r_test_frame_helper_respects_each_column_independently() -> pyo3::PyResult<()> { todo!("port tests/test_fill_safe.py::test_frame_helper_respects_each_column_independently") }

/// python: def test_leading_gap_columns_reports_only_real_heads()
pub fn r_test_leading_gap_columns_reports_only_real_heads() -> pyo3::PyResult<()> { todo!("port tests/test_fill_safe.py::test_leading_gap_columns_reports_only_real_heads") }

/// Guard against a regression reintroducing ``ffill().bfill()``.
/// python: def test_no_site_still_uses_naive_bfill_in_estimation()
pub fn r_test_no_site_still_uses_naive_bfill_in_estimation() -> pyo3::PyResult<()> { todo!("port tests/test_fill_safe.py::test_no_site_still_uses_naive_bfill_in_estimation") }

