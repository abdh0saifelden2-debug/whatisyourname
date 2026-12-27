//! MIRROR of `operator1/estimation/fill_safe.py`.
//! Fill helpers that cannot reach backwards in time.
//! 
//! ## Why this exists
//! 
//! ``ffill().bfill()`` is the usual way to prepare a feature matrix, and it looks
//! harmless: forward-fill carries the last known value forward, then backward-fill
//! tidies up the remaining holes. The problem is exactly what that tidying does. If
//! a column has no value until row 30, ``bfill`` copies row 30's value back onto
//! rows 0-29 -- values that did not exist yet. For a point-in-time pipeline that is
//! look-ahead, and it is silent.
//! 
//! Measured on the real archived cache
//! (``cache/kaggle/.../M_cache.parquet``, 24 monthly rows x 342 columns), **27
//! columns have a leading gap**, and some are severe: ``benchmark_return_1d`` and
//! ``sector_leader_SMH`` are first valid on the *last* row, ``momentum_12_1`` a
//! year after the frame starts. ``sma_200`` and ``macd_signal`` start a month late.
//! Any ``bfill`` over those columns invents up to 23 rows of history.
//! 
//! The three cases behave differently, which is the whole point:
//! 
//! ===============  ==========================  =========================
//! layout           ``ffill().bfill()``          :func:`ffill_bfill_within`
//! ===============  ==========================  =========================
//! leading gap      fills rows before the 1st   leaves them NaN
//! mid-frame gap    fills from the next value   same
//! trailing gap     unaffected (ffill covers)   same
//! ===============  ==========================  =========================
//! 
//! So this module is not a "safer approximation" -- for every case except the one
//! that leaks, it returns exactly what ``ffill().bfill()`` returned.
//! 
//! ## What to use
//! 
//! * :func:`ffill_bfill_within` -- drop-in for ``s.ffill().bfill()``.
//! * :func:`ffill_bfill_frame` -- the same over a DataFrame's columns.
//! 
//! Neither ever writes a value at a position earlier than that column's first real
//! observation. That property is what makes them safe; a test pins it.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Forward-fill, then backward-fill *inside* the observed span only.
/// python: def ffill_bfill_within(series)
pub fn r_ffill_bfill_within() -> pyo3::PyResult<()> { todo!("port operator1/estimation/fill_safe.py::ffill_bfill_within") }

/// Apply :func:`ffill_bfill_within` to every column of *frame*.
/// python: def ffill_bfill_frame(frame)
pub fn r_ffill_bfill_frame() -> pyo3::PyResult<()> { todo!("port operator1/estimation/fill_safe.py::ffill_bfill_frame") }

/// Columns whose first value is not at the first row.
/// python: def leading_gap_columns(frame)
pub fn r_leading_gap_columns() -> pyo3::PyResult<()> { todo!("port operator1/estimation/fill_safe.py::leading_gap_columns") }

