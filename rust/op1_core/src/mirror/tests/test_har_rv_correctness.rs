//! MIRROR of `tests/test_har_rv_correctness.py`.
//! HAR-RV: the forecast must be the forecast, and its error must be measured (M3/O3/O5).
//! 
//! Research: `plans/m3-har-rv-correctness-plan.md`. Donor: **`bashtage/arch` 8.0.0**
//! (already a dependency) — `arch/univariate/mean.py:478` `class HARX(ARCHModel)` and
//! `arch/univariate/base.py:2913` `class ARCHModelForecast`.
//! 
//! THE TRAP, because the donor's own docstring is generic and would mislead a reader:
//! 
//!     mean     : "Forecasts of the conditional mean"
//!     variance : "Forecasts of the conditional variance"
//! 
//! For HARX fitted to a **variance** target those two descriptions are both literally
//! true and mean different things. HARX is an `ARCHModel` — a *mean* model — so:
//! 
//! * `forecast().mean` is the conditional mean of the realized-variance target: the
//!   HAR forecast, which is what the model exists to produce;
//! * `forecast().variance` is the forecast variance of `y` **around that mean**, whose
//!   `.residual_variance` component is constant and equals `sigma2`.
//! 
//! Measured on arch 8.0.0, 500-point GARCH-like series:
//!     mean     [1.335838 1.411947 1.416566]   tracks y.mean()=1.3924, varies by horizon
//!     variance [4.377198 4.395541 4.395569]   ~= sigma2 = 4.3772
//!     residvar [4.377198 4.377198 4.377198]   constant
//! 
//! The repo read `.variance`, so the published "volatility_har" was a near-CONSTANT
//! (sd 0.000129 over 60 origins vs actual vol sd 0.007059), 2.1x too high, and lost to
//! the naive forecast (rmse 0.013042 vs 0.010807). And because `rmse` was left NaN, the
//! inverse-RMSE weighter skipped it — the only reason the wrong quantity never entered
//! a weighted mean. That is M2's lesson repeating: unmeasurable error hides a real bug.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// A series with genuine volatility clustering, so HAR has structure to model.
/// python: def _clustered_cache(periods, seed)
pub fn r__clustered_cache() -> pyo3::PyResult<()> { todo!("port tests/test_har_rv_correctness.py::_clustered_cache") }

/// python: def _run(cache)
pub fn r__run() -> pyo3::PyResult<()> { todo!("port tests/test_har_rv_correctness.py::_run") }

/// The defect: a constant is the signature of reading a parameter, not a forecast.
/// python: def test_forecast_varies_with_horizon_instead_of_being_constant()
pub fn r_test_forecast_varies_with_horizon_instead_of_being_constant() -> pyo3::PyResult<()> { todo!("port tests/test_har_rv_correctness.py::test_forecast_varies_with_horizon_instead_of_being_constant") }

/// A 2.1x level error must not survive: the forecast must be a plausible vol.
/// python: def test_forecast_is_on_the_same_scale_as_realized_volatility()
pub fn r_test_forecast_is_on_the_same_scale_as_realized_volatility() -> pyo3::PyResult<()> { todo!("port tests/test_har_rv_correctness.py::test_forecast_is_on_the_same_scale_as_realized_volatility") }

/// The donor-level check, independent of our wiring.
/// python: def test_conditional_mean_beats_residual_variance_by_construction()
pub fn r_test_conditional_mean_beats_residual_variance_by_construction() -> pyo3::PyResult<()> { todo!("port tests/test_har_rv_correctness.py::test_conditional_mean_beats_residual_variance_by_construction") }

/// The old comment claimed "no comparable error exists". That was false.
/// python: def test_rmse_is_measured_not_nan()
pub fn r_test_rmse_is_measured_not_nan() -> pyo3::PyResult<()> { todo!("port tests/test_har_rv_correctness.py::test_rmse_is_measured_not_nan") }

/// A measured error must be a real number, not a degenerate one.
/// python: def test_rmse_is_not_trivially_zero_or_absurd()
pub fn r_test_rmse_is_not_trivially_zero_or_absurd() -> pyo3::PyResult<()> { todo!("port tests/test_har_rv_correctness.py::test_rmse_is_not_trivially_zero_or_absurd") }

/// Skill check against baselines a real-time forecaster could actually use.
/// python: def test_rmse_beats_a_causal_baseline()
pub fn r_test_rmse_beats_a_causal_baseline() -> pyo3::PyResult<()> { todo!("port tests/test_har_rv_correctness.py::test_rmse_beats_a_causal_baseline") }

/// Measured before the fix: `variables=["close","volatility_har"]` left that
/// python: def test_har_no_longer_collides_with_a_real_variable()
pub fn r_test_har_no_longer_collides_with_a_real_variable() -> pyo3::PyResult<()> { todo!("port tests/test_har_rv_correctness.py::test_har_no_longer_collides_with_a_real_variable") }

/// The containment guarantee the reserved name buys.
/// python: def test_har_cannot_enter_another_variables_bma()
pub fn r_test_har_cannot_enter_another_variables_bma() -> pyo3::PyResult<()> { todo!("port tests/test_har_rv_correctness.py::test_har_cannot_enter_another_variables_bma") }

