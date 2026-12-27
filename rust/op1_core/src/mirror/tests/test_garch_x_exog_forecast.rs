//! MIRROR of `tests/test_garch_x_exog_forecast.py`.
//! GARCH-X can finally forecast: future exogenous values must be supplied (M7c).
//! 
//! Research + comparison: `plans/m7c-garch-x-exog-forecast-plan.md`. Donor: `bashtage/arch` 8.0.0
//! `ARX.forecast(..., *, x=None)`.
//! 
//! ## The defect
//! 
//! `ARX(y, x=X).fit().forecast(horizon=h)` **requires** `x=`, and arch says so:
//! 
//!     TypeError: x is None but the model contains exogenous variables.
//!     You must provide expected values to use for the exogenous variables to construct forecasts.
//! 
//! Our GARCH-X block never passed it, so the branch raised every single time, fell through to plain
//! GARCH via the broad `except`, and `model_name="garch_x"` was **never returned in production**.
//! M7 made the failure audible; this makes it work.
//! 
//! ## The decision, and why it is settled rather than assumed
//! 
//! arch delegates the choice — it offers no hold-last default. Measured on a 300-point fixture:
//! 
//!     (a) no x             -> TypeError
//!     (b) x = last value   -> vol = [0.009896 0.009919 0.009919 0.009919 0.009919]
//!     (c) x = trailing mean-> vol = [0.009896 0.009919 0.009919 0.009919 0.009919]
//!     (d) last vs mean     -> 0.000% relative difference
//! 
//! So the policy is empirically immaterial here (the exogenous term enters the conditional MEAN;
//! the variance is driven by the GARCH recursion). **Hold-last** was chosen because it adds no
//! modelling assumption and matches the rest of the module.
//! 
//! ## The shape trap
//! 
//! arch accepts `(nforecast, horizon)` **only for a single exogenous variable**. With several it
//! requires a **3-d** array where `x[j]` is the j-th column. Broadcasting `(1, n_features)` is
//! rejected with *"1- and 2-dimensional x values can only be used when there is a single exogenous
//! variable"* — and the M7 instrumentation reports that reason rather than failing silently, which
//! is how the shape is diagnosed in one step.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _data(n, seed)
pub fn r__data() -> pyo3::PyResult<()> { todo!("port tests/test_garch_x_exog_forecast.py::_data") }

/// THE test. Before the fix this always returned `garch` with a garch_x_failed error.
/// python: def test_garch_x_is_actually_reachable()
pub fn r_test_garch_x_is_actually_reachable() -> pyo3::PyResult<()> { todo!("port tests/test_garch_x_exog_forecast.py::test_garch_x_is_actually_reachable") }

/// A forecast of order 1e-3 against |r| ~ 8e-3 would mean a units error.
/// python: def test_garch_x_forecast_is_on_the_volatility_scale()
pub fn r_test_garch_x_forecast_is_on_the_volatility_scale() -> pyo3::PyResult<()> { todo!("port tests/test_garch_x_exog_forecast.py::test_garch_x_forecast_is_on_the_volatility_scale") }

/// arch accepts 2-d only for ONE exog variable; that case must work too.
/// python: def test_single_exogenous_variable_uses_the_2d_form()
pub fn r_test_single_exogenous_variable_uses_the_2d_form() -> pyo3::PyResult<()> { todo!("port tests/test_garch_x_exog_forecast.py::test_single_exogenous_variable_uses_the_2d_form") }

/// Non-regression: without extra variables nothing changes.
/// python: def test_no_exog_still_uses_plain_garch()
pub fn r_test_no_exog_still_uses_plain_garch() -> pyo3::PyResult<()> { todo!("port tests/test_garch_x_exog_forecast.py::test_no_exog_still_uses_plain_garch") }

/// `fit_garch_midas` builds its own ARX WITHOUT exog, so its forecast needs no `x=`.
/// python: def test_garch_midas_is_unaffected()
pub fn r_test_garch_midas_is_unaffected() -> pyo3::PyResult<()> { todo!("port tests/test_garch_x_exog_forecast.py::test_garch_midas_is_unaffected") }

/// The validation AND final forecast calls both need `x=`.
/// python: def test_both_forecast_calls_supply_future_exog()
pub fn r_test_both_forecast_calls_supply_future_exog() -> pyo3::PyResult<()> { todo!("port tests/test_garch_x_exog_forecast.py::test_both_forecast_calls_supply_future_exog") }

/// The policy is a decision, so it must be visible rather than merely applied.
/// python: def test_hold_last_policy_is_logged()
pub fn r_test_hold_last_policy_is_logged() -> pyo3::PyResult<()> { todo!("port tests/test_garch_x_exog_forecast.py::test_hold_last_policy_is_logged") }

/// 1 exog -> 2-d (1, horizon); N exog -> 3-d with N panels.
/// python: def test_exog_shape_matches_the_donor_contract()
pub fn r_test_exog_shape_matches_the_donor_contract() -> pyo3::PyResult<()> { todo!("port tests/test_garch_x_exog_forecast.py::test_exog_shape_matches_the_donor_contract") }

