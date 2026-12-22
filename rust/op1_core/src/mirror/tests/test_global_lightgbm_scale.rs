//! MIRROR of `tests/test_global_lightgbm_scale.py`.
//! `global_lightgbm` must not be order-of-magnitude wrong, and must report its error.
//! 
//! M2 in `plans/model-quality-ledger.md`. Two defects, both measured:
//! 
//! **Scale.** `_fit_global_lightgbm` pools **one** regression across targets spanning
//! ten orders of magnitude. Measured on a real run:
//! 
//!     var_id      count       mean          std
//!     close         337  9.885e+01    1.046e+01
//!     revenue       337  1.116e+09    4.884e+07
//!     fcf_yield     337  3.579e-02    2.442e-03
//! 
//! with every *feature* also a raw level. A squared-error objective is dominated by
//! `revenue`, so the tree split on revenue-sized thresholds and extrapolated without
//! bound for the small-scale targets: `close` 5d came out at **-198413** against an
//! actual of 83.88 (**2365x** off) and `fcf_yield` at **22195** against 0.040
//! (**554890x** off), while `revenue` was accurate at 0.988. The fix normalises each
//! series by its own `SeriesScale` before pooling and inverts after.
//! 
//! **Unmeasured error.** The model reported `rmse=nan`. That excluded it from
//! `compute_ensemble_weights` (which skips NaN) — the only reason the scale bug never
//! reached a weighted average — and meant nothing could tell whether its forecasts
//! were any good, which is why the bug survived. It now computes a per-variable
//! holdout RMSE in original units.
//! 
//! The bound test below is the one that would have caught the original defect on day
//! one: before the fix it fails by a factor of 2365.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// A cache whose variables deliberately span ten orders of magnitude.
/// python: def _mixed_scale_cache(periods)
pub fn r__mixed_scale_cache() -> pyo3::PyResult<()> { todo!("port tests/test_global_lightgbm_scale.py::_mixed_scale_cache") }

/// python: def _lgbm_metrics(result, var)
pub fn r__lgbm_metrics() -> pyo3::PyResult<()> { todo!("port tests/test_global_lightgbm_scale.py::_lgbm_metrics") }

/// invert(normalise(x)) == x, since the fix depends on it exactly.
/// python: def test_series_scale_round_trips()
pub fn r_test_series_scale_round_trips() -> pyo3::PyResult<()> { todo!("port tests/test_global_lightgbm_scale.py::test_series_scale_round_trips") }

/// Different magnitudes must land in the same range -- that is the whole point.
/// python: def test_series_scale_normalises_dimensionlessly()
pub fn r_test_series_scale_normalises_dimensionlessly() -> pyo3::PyResult<()> { todo!("port tests/test_global_lightgbm_scale.py::test_series_scale_normalises_dimensionlessly") }

/// A constant segment has std 0; dividing by it would produce inf/nan.
/// python: def test_series_scale_floors_a_constant_series()
pub fn r_test_series_scale_floors_a_constant_series() -> pyo3::PyResult<()> { todo!("port tests/test_global_lightgbm_scale.py::test_series_scale_floors_a_constant_series") }

/// python: def test_series_scale_handles_all_nan()
pub fn r_test_series_scale_handles_all_nan() -> pyo3::PyResult<()> { todo!("port tests/test_global_lightgbm_scale.py::test_series_scale_handles_all_nan") }

/// Frozen so a scale cannot be mutated between normalise and invert.
/// python: def test_series_scale_is_frozen()
pub fn r_test_series_scale_is_frozen() -> pyo3::PyResult<()> { todo!("port tests/test_global_lightgbm_scale.py::test_series_scale_is_frozen") }

/// The defect that survived because nothing measured this model's error.
/// python: def test_global_lightgbm_forecast_is_within_a_sane_band()
pub fn r_test_global_lightgbm_forecast_is_within_a_sane_band() -> pyo3::PyResult<()> { todo!("port tests/test_global_lightgbm_scale.py::test_global_lightgbm_forecast_is_within_a_sane_band") }

/// Revenue was accurate before the fix (0.988) and must stay accurate.
/// python: def test_global_lightgbm_does_not_degrade_the_large_scale_target()
pub fn r_test_global_lightgbm_does_not_degrade_the_large_scale_target() -> pyo3::PyResult<()> { todo!("port tests/test_global_lightgbm_scale.py::test_global_lightgbm_does_not_degrade_the_large_scale_target") }

/// `rmse=nan` excluded it from weighting and hid the scale bug.
/// python: def test_global_lightgbm_reports_a_finite_rmse()
pub fn r_test_global_lightgbm_reports_a_finite_rmse() -> pyo3::PyResult<()> { todo!("port tests/test_global_lightgbm_scale.py::test_global_lightgbm_reports_a_finite_rmse") }

/// The RMSE must be comparable with other models' RMSE for the same variable.
/// python: def test_holdout_rmse_is_in_original_units()
pub fn r_test_holdout_rmse_is_in_original_units() -> pyo3::PyResult<()> { todo!("port tests/test_global_lightgbm_scale.py::test_holdout_rmse_is_in_original_units") }

/// Every variable's normalised target must be comparable, or pooling recurs.
/// python: def test_normalisation_does_not_change_the_pooled_target_scale()
pub fn r_test_normalisation_does_not_change_the_pooled_target_scale() -> pyo3::PyResult<()> { todo!("port tests/test_global_lightgbm_scale.py::test_normalisation_does_not_change_the_pooled_target_scale") }

