//! MIRROR of `tests/test_position_signal_alpha.py`.
//! The position signal must react to a price forecast, not a dead column.
//! 
//! Regression guard for a defect the plans folder describes as the archetype:
//! ``_compute_position_signal`` read ``forecasts["return_5d"]``, but ``return_5d``
//! is a *derived cache column* (``close.pct_change(5)``) and never a forecast
//! target -- no model writes ``forecasts["return_5d"]``, and the survival tiers
//! list only ``close``/``return_1d``. So ``alpha`` was permanently ``0.0`` and the
//! hardcoded ``_grade_alpha`` table always won, making the "prediction" a constant
//! lookup.
//! 
//! These tests pin the replacement contract:
//! 
//! * a ``close`` forecast produces a real forward return (price ratio, not 0.0);
//! * an absent forecast raises no exception and still yields a usable signal;
//! * the derivation returns ``None`` (never ``0.0``) when it genuinely cannot
//!   measure, so "unknown" stays distinguishable from "flat".
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Minimal stand-in for ForecastResult (only ``forecasts`` is read).
pub struct _ForecastResult {
    // TODO: fields from the Python implementation
}

impl _ForecastResult {
    /// python: def __init__(self, forecasts)
    pub fn r___init__(&self) -> pyo3::PyResult<()> { todo!("port tests/test_position_signal_alpha.py::_ForecastResult.__init__") }
}

/// python: def _cache(last_close, n)
pub fn r__cache() -> pyo3::PyResult<()> { todo!("port tests/test_position_signal_alpha.py::_cache") }

/// A +10% 5d close forecast must produce alpha ~0.10, not 0.0.
/// python: def test_close_forecast_yields_forward_return()
pub fn r_test_close_forecast_yields_forward_return() -> pyo3::PyResult<()> { todo!("port tests/test_position_signal_alpha.py::test_close_forecast_yields_forward_return") }

/// A -5% forecast must be negative -- sign is what the signal consumes.
/// python: def test_downside_forecast_is_negative()
pub fn r_test_downside_forecast_is_negative() -> pyo3::PyResult<()> { todo!("port tests/test_position_signal_alpha.py::test_downside_forecast_is_negative") }

/// Unknown must never masquerade as 'measured as flat'.
/// python: def test_missing_forecast_returns_none_not_zero()
pub fn r_test_missing_forecast_returns_none_not_zero() -> pyo3::PyResult<()> { todo!("port tests/test_position_signal_alpha.py::test_missing_forecast_returns_none_not_zero") }

/// No cache, or a cache without close, is unmeasurable rather than zero.
/// python: def test_missing_cache_or_close_returns_none()
pub fn r_test_missing_cache_or_close_returns_none() -> pyo3::PyResult<()> { todo!("port tests/test_position_signal_alpha.py::test_missing_cache_or_close_returns_none") }

/// NaN/inf forecasts and a non-positive last close cannot form a ratio.
/// python: def test_non_finite_and_non_positive_inputs_are_rejected()
pub fn r_test_non_finite_and_non_positive_inputs_are_rejected() -> pyo3::PyResult<()> { todo!("port tests/test_position_signal_alpha.py::test_non_finite_and_non_positive_inputs_are_rejected") }

/// End to end: a strong upside forecast must beat the grade-table fallback.
/// python: def test_position_signal_consumes_the_forecast()
pub fn r_test_position_signal_consumes_the_forecast() -> pyo3::PyResult<()> { todo!("port tests/test_position_signal_alpha.py::test_position_signal_consumes_the_forecast") }

