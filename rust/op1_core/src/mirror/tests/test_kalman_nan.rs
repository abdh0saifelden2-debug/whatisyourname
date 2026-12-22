//! MIRROR of `tests/test_kalman_nan.py`.
//! Kalman must model missing observations, not delete the timeline (M6).
//! 
//! Research: `plans/m6-kalman-nan-handling-plan.md`. Donor: **`statsmodels`**
//! `tsa/statespace/structural.py::UnobservedComponents` (already a dependency;
//! `pykalman` is absent from this environment).
//! 
//! ## The defect
//! 
//! `fit_kalman`'s docstring has always promised that missing observations are handled
//! "natively". The code defeated that:
//! 
//!     clean = series[~np.isnan(series)]        # compact the series
//!     train, test = _split_train_test(clean)   # split the COMPACTED index
//! 
//! Measured before the fix, 1-in-7 NaN over 300 points: `n_train=218` from 257 non-NaN
//! values. Every gap was treated as a step that never happened, so the model was fitted
//! against a timeline that does not exist, and the train/test boundary stopped
//! corresponding to real dates. Gaps in a financial series are weekends, filing lags and
//! suspensions, not nothing.
//! 
//! The donor supports the documented behaviour: `UnobservedComponents` on an array with
//! 43 NaN values reports **`nobs == 300`** — it keeps the timeline and treats NaN as a
//! missing observation. So the fix was to stop defeating the donor, not to implement
//! anything.
//! 
//! ## What is NOT a defect, recorded so it is not "fixed" later
//! 
//! A local-level model's h-step forecast **is** the current level, so the output is
//! constant across horizons by construction. Measured: the constant sat 0.000145 from the
//! last actual. Two of my own hypotheses were retracted after measurement — "flat means it
//! is not forecasting" and "the fit does not converge" (`converged=True`, 13 iterations).
//! `test_local_level_forecast_is_flat_by_construction` pins this.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _walk(n, seed)
pub fn r__walk() -> pyo3::PyResult<()> { todo!("port tests/test_kalman_nan.py::_walk") }

/// python: def _with_gaps(series, every)
pub fn r__with_gaps() -> pyo3::PyResult<()> { todo!("port tests/test_kalman_nan.py::_with_gaps") }

/// The fix. `n_train` must reflect real dates, not the compacted count.
/// python: def test_nan_series_fits_and_keeps_the_timeline()
pub fn r_test_nan_series_fits_and_keeps_the_timeline() -> pyo3::PyResult<()> { todo!("port tests/test_kalman_nan.py::test_nan_series_fits_and_keeps_the_timeline") }

/// `n_train` must depend on the SERIES LENGTH, not on how many values are present.
/// python: def test_timeline_is_preserved_for_any_gap_density()
pub fn r_test_timeline_is_preserved_for_any_gap_density() -> pyo3::PyResult<()> { todo!("port tests/test_kalman_nan.py::test_timeline_is_preserved_for_any_gap_density") }

/// When there are no gaps, the old and new code pass identical data.
/// python: def test_no_nan_output_is_unchanged_by_the_fix()
pub fn r_test_no_nan_output_is_unchanged_by_the_fix() -> pyo3::PyResult<()> { todo!("port tests/test_kalman_nan.py::test_no_nan_output_is_unchanged_by_the_fix") }

/// The minimum-observation gate must still fire on an OBSERVED count.
/// python: def test_gate_refuses_a_series_with_too_few_observations()
pub fn r_test_gate_refuses_a_series_with_too_few_observations() -> pyo3::PyResult<()> { todo!("port tests/test_kalman_nan.py::test_gate_refuses_a_series_with_too_few_observations") }

/// A long, sparse series passes the gate only when its OBSERVED count suffices.
/// python: def test_gate_counts_observations_not_length()
pub fn r_test_gate_counts_observations_not_length() -> pyo3::PyResult<()> { todo!("port tests/test_kalman_nan.py::test_gate_counts_observations_not_length") }

/// Flat across horizons is CORRECT for a local-level model, not a bug.
/// python: def test_local_level_forecast_is_flat_by_construction()
pub fn r_test_local_level_forecast_is_flat_by_construction() -> pyo3::PyResult<()> { todo!("port tests/test_kalman_nan.py::test_local_level_forecast_is_flat_by_construction") }

/// Quality guard, measured at plan time: 2.21736 (Kalman) vs 2.72056 (naive).
/// python: def test_kalman_beats_naive_on_a_noisy_series()
pub fn r_test_kalman_beats_naive_on_a_noisy_series() -> pyo3::PyResult<()> { todo!("port tests/test_kalman_nan.py::test_kalman_beats_naive_on_a_noisy_series") }

