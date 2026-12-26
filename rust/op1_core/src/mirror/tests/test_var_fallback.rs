//! MIRROR of `tests/test_var_fallback.py`.
//! VAR must say when it substituted AR(1) (M8).
//! 
//! Research + comparison: `plans/m8-var-fallback-plan.md`. Donors: `statsmodels`
//! `tsa/vector_ar` (via `statsmodels.tsa.api.VAR`) and `tsa/ar_model.AutoReg`.
//! 
//! ## The defect
//! 
//! `fit_var` falls back to a univariate AR(1) on any failure. That is a reasonable
//! engineering choice -- measured, on a target deliberately driven by another column, AR(1)
//! was only **1.02x** worse (rmse 0.617461 vs 0.607030), so the substitution does not cost
//! much accuracy. What was wrong is that **nothing said it happened**:
//! 
//!     model_name = 'ar1'      <- the only signal
//!     fitted     = True
//!     error      = None       <- no reason recorded
//!     forecasts  = [-0.0087  0.0444  0.0399]
//! 
//! The VAR's failure reason was assigned to `parent_metrics`, an object the caller never
//! receives, and then a fresh `ModelMetrics` was returned. The cascade sets
//! `model_failed_var=True` only when `fcast is None`, which a successful fallback prevents --
//! so from its point of view a working VAR had been fitted.
//! 
//! This is the same "reports the wrong good news" pattern as the silent GARCH-X fallback
//! (M7), and the same class as F09/F24: a mechanism that is real but not observable.
//! 
//! ## A claim I retracted at the comparison step
//! 
//! I expected AR(1) to be materially worse. Measured 1.02x. The plan records that, so the
//! docstring here does not overstate what the fallback costs.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _frame(n, seed)
pub fn r__frame() -> pyo3::PyResult<()> { todo!("port tests/test_var_fallback.py::_frame") }

/// A VAR failure must be visible on the record the caller actually receives.
/// python: def test_forced_failure_names_the_fallback_and_keeps_the_reason()
pub fn r_test_forced_failure_names_the_fallback_and_keeps_the_reason() -> pyo3::PyResult<()> { todo!("port tests/test_var_fallback.py::test_forced_failure_names_the_fallback_and_keeps_the_reason") }

/// The second fallback entry point has the same contract.
/// python: def test_insufficient_observations_route_also_reports_the_reason()
pub fn r_test_insufficient_observations_route_also_reports_the_reason() -> pyo3::PyResult<()> { todo!("port tests/test_var_fallback.py::test_insufficient_observations_route_also_reports_the_reason") }

/// Non-regression: a successful VAR must not gain a spurious error string.
/// python: def test_clean_var_still_reports_its_own_name_without_an_error()
pub fn r_test_clean_var_still_reports_its_own_name_without_an_error() -> pyo3::PyResult<()> { todo!("port tests/test_var_fallback.py::test_clean_var_still_reports_its_own_name_without_an_error") }

/// A consumer that only reads `model_name` must be able to tell them apart.
/// python: def test_the_two_paths_are_distinguishable_by_name_alone()
pub fn r_test_the_two_paths_are_distinguishable_by_name_alone() -> pyo3::PyResult<()> { todo!("port tests/test_var_fallback.py::test_the_two_paths_are_distinguishable_by_name_alone") }

/// `_ar_models` must contain the new name, or the fallback silently drops out.
/// python: def test_fallback_name_is_recognised_by_the_long_horizon_dispatch()
pub fn r_test_fallback_name_is_recognised_by_the_long_horizon_dispatch() -> pyo3::PyResult<()> { todo!("port tests/test_var_fallback.py::test_fallback_name_is_recognised_by_the_long_horizon_dispatch") }

/// The refit must not be capped more tightly than the training fit.
/// python: def test_refit_cap_uses_the_full_data_length()
pub fn r_test_refit_cap_uses_the_full_data_length() -> pyo3::PyResult<()> { todo!("port tests/test_var_fallback.py::test_refit_cap_uses_the_full_data_length") }

