//! MIRROR of `tests/test_ets_fast_ensemble.py`.
//! ETS and the fast ensemble: what survived measurement, and what did not (M9).
//! 
//! Research + comparison: `plans/m9-ets-fast-ensemble-plan.md`. Donor:
//! **`statsforecast` 2.0.3** — read from the installed package (`inspect.signature` and
//! docstrings), which is authoritative for the version actually running.
//! 
//! ## Four of my claims were killed at the comparison step
//! 
//! This file is mostly a record of what is NOT a defect, because asserting a fix for a
//! non-defect is worse than asserting nothing.
//! 
//! 1. **"`season_length=63` fits a spurious 63-day season."** Wrong. The donor's parameter is
//!    *observations per unit of time* (`AutoETS`: "Ex: 24 Hourly data"), so 63 is a cycle
//!    length rather than a unit — but measured, `season_length=1` and `season_length=63`
//!    return **identical** metrics (mae 1.622177, rmse 1.780024) because `model='ZZZ'` lets
//!    AutoETS decline the seasonal term. Misdescribed, not harmful. Documented, not changed.
//! 2. **"AutoETS silently fails for season_length 5/21/63, returning without raising."**
//!    Wrong, and it nearly became a false bug report. The silence came from my measurement
//!    harness and the scratch filesystem truncating writes. Re-run with flushed line output:
//!    `fit()` returns normally for every value, and our `fit_ets` produces `fitted=True`,
//!    `error=None`, finite forecasts.
//! 3. **"The fast ensemble's metrics are misaligned with its own horizon."** Overstated: they
//!    are aligned for the steps they cover.
//! 4. **"`_fit_fast_ensemble` silently discards half its evidence."** Wrong in production. I
//!    measured with `n_forecast=21` against a 45-point test window and saw `n_test=21`; but
//!    production passes `max_horizon=252`, so `min(45, 252) = 45` was already the full window.
//!    The change is robustness for small-horizon callers, not a live fix.
//! 
//! ## What actually survived
//! 
//! `fit_ets`'s failure path logged at **DEBUG** — the same pattern that kept HAR-RV dead for
//! its whole life (F04) and that M7 fixed for GARCH-X. Now `warning`, with the reason still
//! carried on the record.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _series(n, seed)
pub fn r__series() -> pyo3::PyResult<()> { todo!("port tests/test_ets_fast_ensemble.py::_series") }

/// The model was never broken; this pins that so the retraction stays retracted.
/// python: def test_ets_fits_and_reports_no_error()
pub fn r_test_ets_fits_and_reports_no_error() -> pyo3::PyResult<()> { todo!("port tests/test_ets_fast_ensemble.py::test_ets_fits_and_reports_no_error") }

/// The measurement behind retraction #1, asserted.
/// python: def test_season_length_does_not_change_the_result_on_trend_data()
pub fn r_test_season_length_does_not_change_the_result_on_trend_data() -> pyo3::PyResult<()> { todo!("port tests/test_ets_fast_ensemble.py::test_season_length_does_not_change_the_result_on_trend_data") }

/// The one surviving defect: an ETS failure must not be invisible.
/// python: def test_ets_failure_is_logged_at_warning_not_debug()
pub fn r_test_ets_failure_is_logged_at_warning_not_debug() -> pyo3::PyResult<()> { todo!("port tests/test_ets_fast_ensemble.py::test_ets_failure_is_logged_at_warning_not_debug") }

/// With the n_forecast production actually passes, the whole window is scored.
/// python: def test_fast_ensemble_scores_the_full_test_window_in_production()
pub fn r_test_fast_ensemble_scores_the_full_test_window_in_production() -> pyo3::PyResult<()> { todo!("port tests/test_ets_fast_ensemble.py::test_fast_ensemble_scores_the_full_test_window_in_production") }

/// A small n_forecast must not claim to have scored more than it produced.
/// python: def test_fast_ensemble_bounds_scoring_by_its_own_length()
pub fn r_test_fast_ensemble_bounds_scoring_by_its_own_length() -> pyo3::PyResult<()> { todo!("port tests/test_ets_fast_ensemble.py::test_fast_ensemble_bounds_scoring_by_its_own_length") }

/// The change touches measurement only: the ensemble path must be identical.
/// python: def test_fast_ensemble_forecast_is_unchanged_by_the_metric_bound()
pub fn r_test_fast_ensemble_forecast_is_unchanged_by_the_metric_bound() -> pyo3::PyResult<()> { todo!("port tests/test_ets_fast_ensemble.py::test_fast_ensemble_forecast_is_unchanged_by_the_metric_bound") }

/// The `< 10 valid` guard must still decline cleanly rather than raise.
/// python: def test_fast_ensemble_survives_a_short_series()
pub fn r_test_fast_ensemble_survives_a_short_series() -> pyo3::PyResult<()> { todo!("port tests/test_ets_fast_ensemble.py::test_fast_ensemble_survives_a_short_series") }

