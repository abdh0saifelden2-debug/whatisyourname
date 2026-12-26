//! MIRROR of `tests/test_real_activities_manipulation.py`.
//! R82: `_compute_real_activities_manipulation` must actually run and measure.
//! 
//! Three defects made this method return all-None on every call since it was written:
//!   1. `ta_safe.reciprocal()` -- no such method on a pandas Series (AttributeError, always).
//!   2. `residuals[-1]` on an (n,1) array -- TypeError, always.
//!   3. no degrees-of-freedom floor, so n=k+1 saturated the OLS and reported a machine-epsilon
//!      residual as a measured one.
//! Each test below fails against the pre-fix code.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _frames(n, ocf_last)
pub fn r__frames() -> pyo3::PyResult<()> { todo!("port tests/test_real_activities_manipulation.py::_frames") }

/// Pre-fix this returned all None because `Series.reciprocal()` raised on EVERY call.
/// python: def test_the_method_runs_at_all()
pub fn r_test_the_method_runs_at_all() -> pyo3::PyResult<()> { todo!("port tests/test_real_activities_manipulation.py::test_the_method_runs_at_all") }

/// The measured residual must be SIGNED: a real CFO collapse is negative, not ~0.
/// python: def test_a_cfo_collapse_yields_a_negative_residual()
pub fn r_test_a_cfo_collapse_yields_a_negative_residual() -> pyo3::PyResult<()> { todo!("port tests/test_real_activities_manipulation.py::test_a_cfo_collapse_yields_a_negative_residual") }

/// The floor is PER REGRESSION, because each uses a different k.
/// python: def test_each_regression_declines_when_its_own_df_would_be_too_small()
pub fn r_test_each_regression_declines_when_its_own_df_would_be_too_small() -> pyo3::PyResult<()> { todo!("port tests/test_real_activities_manipulation.py::test_each_regression_declines_when_its_own_df_would_be_too_small") }

