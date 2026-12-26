//! MIRROR of `tests/test_garch_correctness.py`.
//! GARCH and GARCH-MIDAS: units, alignment, and the attribute that must NOT change (M7).
//! 
//! Research + comparison: `plans/m7-garch-plan.md` (PART 0 and PART 0.5). Donor:
//! **`bashtage/arch` 8.0.0** — `arch/univariate/volatility.py:1463` `class GARCH`, `:2271`
//! `class MIDASHyperbolic`.
//! 
//! ## The single most important test in this file
//! 
//! `test_garch_still_reads_variance_not_mean` asserts that `fit_garch` reads
//! `forecast().variance`. That looks like it contradicts M3, where reading `.variance` was
//! **the bug** — and the difference is the whole point:
//! 
//! * For **HARX**, `HARX` is an `ARCHModel` (a *mean* model) whose volatility process is
//!   constant, so `.variance` degenerated to `sigma2` and `.mean` was the forecast.
//! * For **GARCH**, the volatility process *is* the model, so `.variance` is the conditional
//!   variance forecast. Measured: implied vol 0.005448 against a last |r| of 0.005895.
//! 
//! Applying M3's conclusion mechanically to GARCH would break a working model. The test
//! exists so a future "consistency" edit fails loudly instead of quietly.
//! 
//! ## The two real defects this fixes
//! 
//! **Units (78x).** `fit_garch_midas` computed
//! `sqrt((variance/1e4) * (tau/1e4))` — dividing by 1e4 twice, i.e. 1e-8 under the root
//! where 1e-4 belongs. Measured result 1.02e-04 against a true vol of 7.9e-03. Correct:
//! `sqrt(short_pct2 * tau_pct2) / 100`, which gives 0.010221 vs 0.007929.
//! 
//! **Exog alignment.** `_exog = cache[...].iloc[-len(clean):]` paired a *compacted* return
//! array against the *tail* of the cache. Measured with 2 interior gaps over 100 rows: **69 of
//! 98** positions paired a feature with the wrong return.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _returns(n, seed, vol)
pub fn r__returns() -> pyo3::PyResult<()> { todo!("port tests/test_garch_correctness.py::_returns") }

/// GARCH must keep reading `.variance`. See the module docstring for why.
/// python: def test_garch_still_reads_variance_not_mean()
pub fn r_test_garch_still_reads_variance_not_mean() -> pyo3::PyResult<()> { todo!("port tests/test_garch_correctness.py::test_garch_still_reads_variance_not_mean") }

/// The 78x unit bug. Before the fix this produced ~1e-04 against a true ~8e-03.
/// python: def test_garch_midas_forecast_is_on_the_volatility_scale()
pub fn r_test_garch_midas_forecast_is_on_the_volatility_scale() -> pyo3::PyResult<()> { todo!("port tests/test_garch_correctness.py::test_garch_midas_forecast_is_on_the_volatility_scale") }

/// Pin the composition itself, independent of the fit.
/// python: def test_garch_midas_units_arithmetic()
pub fn r_test_garch_midas_units_arithmetic() -> pyo3::PyResult<()> { todo!("port tests/test_garch_correctness.py::test_garch_midas_units_arithmetic") }

/// The old validation scored `np.full(len(test), vol[0])` -- a flat predictor.
/// python: def test_garch_midas_validates_each_step_not_a_constant()
pub fn r_test_garch_midas_validates_each_step_not_a_constant() -> pyo3::PyResult<()> { todo!("port tests/test_garch_correctness.py::test_garch_midas_validates_each_step_not_a_constant") }

/// The alignment defect, measured directly on the masks the fix uses.
/// python: def test_garch_x_exog_rows_correspond_to_return_rows()
pub fn r_test_garch_x_exog_rows_correspond_to_return_rows() -> pyo3::PyResult<()> { todo!("port tests/test_garch_correctness.py::test_garch_x_exog_rows_correspond_to_return_rows") }

/// No gaps means the mask is all-True, so the two windows are identical.
/// python: def test_garch_x_alignment_is_a_noop_without_nan()
pub fn r_test_garch_x_alignment_is_a_noop_without_nan() -> pyo3::PyResult<()> { todo!("port tests/test_garch_correctness.py::test_garch_x_alignment_is_a_noop_without_nan") }

/// A fallback must be audible, and it must say what happened.
/// python: def test_garch_x_failure_is_reported_not_swallowed()
pub fn r_test_garch_x_failure_is_reported_not_swallowed() -> pyo3::PyResult<()> { todo!("port tests/test_garch_correctness.py::test_garch_x_failure_is_reported_not_swallowed") }

/// `fillna(method=...)` is deprecated in pandas 2.3 and will raise.
/// python: def test_no_deprecated_fillna_method_remains()
pub fn r_test_no_deprecated_fillna_method_remains() -> pyo3::PyResult<()> { todo!("port tests/test_garch_correctness.py::test_no_deprecated_fillna_method_remains") }

