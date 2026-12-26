//! MIRROR of `tests/test_distributional_contract.py`.
//! `distributional` publishes a conditional MEAN and a separate sigma (M4).
//! 
//! **M4's recorded claim was wrong, and this file is what keeps it from coming back.**
//! 
//! `plans/model-quality-ledger.md` recorded: *"Produces a conditional sigma, registered
//! under a level variable name (`close`). Category error waiting to enter a mean."* The
//! code carried the same claim in a comment: *"fit_distributional's forecast column is a
//! conditional sigma, not a point path."*
//! 
//! Both are inverted. Measured, and the donor contract says the same thing:
//! 
//! | Evidence | Value |
//! |---|---|
//! | returned forecast on a series with real signal | **100.5635** |
//! | expected conditional mean `100 + 3*f1[-1]` | **100.5523** |
//! | `metrics.conditional_sigma` | **0.5365** |
//! | true 1-step residual std `(close - 100 - 3*f1)` | **0.5144** |
//! 
//! So the returned array is the conditional **mean** at the target's own scale, and the
//! sigma lives in its own field — no category error, nothing to "fix".
//! 
//! Donor: `stanfordmlgroup/ngboost` `ngboost.py` — `predict()` at :788 is documented
//! "Point prediction of Y at the points X=x" and is implemented as
//! `pred_dist(X).predict()`; `pred_dist()` at :741 returns "the conditional distribution
//! of Y". NGBoost's own public API splits the two, which is what our `(forecasts,
//! metrics.conditional_sigma)` return does.
//! 
//! A second, stronger claim was also retracted while checking this: I briefly believed
//! `prediction_aggregator:3633` double-scaled the sigma (`z * sigma * sqrt(horizon_days)`
//! on top of an already-annualised forecast, inflating a 252d half-width 15.9x). That is
//! **wrong** — `conditional_sigma` is a *1-step* quantity, so `sigma_h = sigma_1*sqrt(h)`
//! is the correct random-walk widening. Verified before writing either claim up.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// A stationary target with a real explanatory feature.
/// python: def _signal_frame(n, seed)
pub fn r__signal_frame() -> pyo3::PyResult<()> { todo!("port tests/test_distributional_contract.py::_signal_frame") }

/// The refutation of M4, asserted directly.
/// python: def test_returned_value_is_the_conditional_mean_not_a_sigma()
pub fn r_test_returned_value_is_the_conditional_mean_not_a_sigma() -> pyo3::PyResult<()> { todo!("port tests/test_distributional_contract.py::test_returned_value_is_the_conditional_mean_not_a_sigma") }

/// The split is the donor's contract: `predict()` vs `pred_dist()`.
/// python: def test_sigma_is_a_separate_field_on_the_metrics()
pub fn r_test_sigma_is_a_separate_field_on_the_metrics() -> pyo3::PyResult<()> { todo!("port tests/test_distributional_contract.py::test_sigma_is_a_separate_field_on_the_metrics") }

/// Why the consumer's `z*sigma*sqrt(horizon_days)` must NOT be "fixed".
/// python: def test_sigma_is_one_step_so_sqrt_h_widening_is_correct()
pub fn r_test_sigma_is_one_step_so_sqrt_h_widening_is_correct() -> pyo3::PyResult<()> { todo!("port tests/test_distributional_contract.py::test_sigma_is_one_step_so_sqrt_h_widening_is_correct") }

/// `_horizon_values` on a 1-element array yields the same value for every horizon.
/// python: def test_forecast_values_are_a_flat_single_point()
pub fn r_test_forecast_values_are_a_flat_single_point() -> pyo3::PyResult<()> { todo!("port tests/test_distributional_contract.py::test_forecast_values_are_a_flat_single_point") }

