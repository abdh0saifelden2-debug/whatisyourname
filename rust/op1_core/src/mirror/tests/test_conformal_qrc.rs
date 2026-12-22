//! MIRROR of `tests/test_conformal_qrc.py`.
//! Conformal calibrators: what is measured correct, and what is OPEN (M12).
//! 
//! Research + comparison: `plans/m12-conformal-plan.md`. Donor: **MAPIE 1.3.0** — the ledger's
//! "already a dependency, unused" claim is verified true (`requirements.txt:37`, installed,
//! zero code references).
//! 
//! ## Two of my suspicions were wrong, and one real defect is OPEN
//! 
//! **WRONG #1 — "the main calibrator under-covers."** Measured 1-D with 800 calibration and 400
//! test points: nominal 0.80/0.90/0.95 delivered **0.8475 / 0.9150 / 0.9650** with widths
//! 2.528/3.477/4.149 against theory 2.563/3.290/3.920. It is *conservative* — the safe
//! direction — and that is what the finite-sample `ceil((n+1)(1-alpha))/n` correction produces.
//! 
//! **WRONG #2 — "the adaptive calibrator collapsed to 0.5."** My probe passed `hit=True` for
//! all 800 updates, so the controller correctly shrank to its floor. With real closed-loop
//! feedback it converges: effective 0.915, empirical 0.895 against a 0.90 target, width 1.566
//! against theory 1.645.
//! 
//! **REAL, and OPEN (M12b).** `QuantileRegressionCalibrator` trained with no external features
//! uses `|residual|` as its only input to predict the **signed** residual. Measured on 600
//! heteroscedastic residuals: interval width **2.3624** against an empirical 5/95 width of
//! **12.0643** — **5.1x too narrow**.
//! 
//! I implemented the obvious fix (query the stored magnitude instead of a zero feature),
//! re-measured, and it had **exactly zero effect**:
//! 
//!     mode=magnitude  magnitude_query=0.7379  ->  width 2.3624
//! 
//! so I probed the model across its whole training range and found it returns a **constant**:
//! `|resid|` = 0.0, 0.74 and 19.0 all give 2.3624. Supplying the same `|resid|` through the
//! *correct* external-feature path also gives 2.3624. **The query was never the problem: the
//! feature carries no signal**, because the conditional quantiles of a symmetric residual do not
//! depend on its magnitude.
//! 
//! That fix was **reverted, not shipped** — 41 plausible lines with a measured zero effect would
//! have been decoration. The real fix is a modelling change (predict the *absolute* residual as a
//! scale target), which needs its own gate; it is recorded as M12b/OPEN rather than smuggled in
//! beside a wiring change.
//! 
//! The tests below therefore **assert the open defect as open**, so it cannot be forgotten and the
//! ineffective "fix" is not retried blind.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _heteroscedastic_residuals(n_each, seed)
pub fn r__heteroscedastic_residuals() -> pyo3::PyResult<()> { todo!("port tests/test_conformal_qrc.py::_heteroscedastic_residuals") }

/// Delivered coverage must be at least nominal. Measured 0.915 for a 0.90 target.
/// python: def test_main_calibrator_is_conservative_not_undercovering()
pub fn r_test_main_calibrator_is_conservative_not_undercovering() -> pyo3::PyResult<()> { todo!("port tests/test_conformal_qrc.py::test_main_calibrator_is_conservative_not_undercovering") }

/// 90% of N(0,1) spans 3.29; ours measured 3.477 -- close, and nobody else's business.
/// python: def test_main_calibrator_width_is_near_normal_theory()
pub fn r_test_main_calibrator_width_is_near_normal_theory() -> pyo3::PyResult<()> { todo!("port tests/test_conformal_qrc.py::test_main_calibrator_width_is_near_normal_theory") }

/// With closed-loop hit feedback it tracks a 0.90 target.
/// python: def test_adaptive_calibrator_converges_under_real_feedback()
pub fn r_test_adaptive_calibrator_converges_under_real_feedback() -> pyo3::PyResult<()> { todo!("port tests/test_conformal_qrc.py::test_adaptive_calibrator_converges_under_real_feedback") }

/// The measured defect, asserted so it stays visible.
/// python: def test_qrc_magnitude_interval_is_far_too_narrow_OPEN_DEFECT()
pub fn r_test_qrc_magnitude_interval_is_far_too_narrow_OPEN_DEFECT() -> pyo3::PyResult<()> { todo!("port tests/test_conformal_qrc.py::test_qrc_magnitude_interval_is_far_too_narrow_OPEN_DEFECT") }

/// The magnitude feature DOES work at the top of its range — measured here via pytest.
/// python: def test_qrc_magnitude_path_responds_at_the_high_end()
pub fn r_test_qrc_magnitude_path_responds_at_the_high_end() -> pyo3::PyResult<()> { todo!("port tests/test_conformal_qrc.py::test_qrc_magnitude_path_responds_at_the_high_end") }

/// Supplying |resid| through the external path also responds, more strongly.
/// python: def test_qrc_external_magnitude_path_responds()
pub fn r_test_qrc_external_magnitude_path_responds() -> pyo3::PyResult<()> { todo!("port tests/test_conformal_qrc.py::test_qrc_external_magnitude_path_responds") }

/// A fabricated +/-10% must not be mistaken for a conformal interval.
/// python: def test_unfitted_interval_is_flagged_by_fitted()
pub fn r_test_unfitted_interval_is_flagged_by_fitted() -> pyo3::PyResult<()> { todo!("port tests/test_conformal_qrc.py::test_unfitted_interval_is_flagged_by_fitted") }

/// `abs(point)*0.10` collapses to zero at point=0 -- a real edge case.
/// python: def test_zero_point_forecast_does_not_produce_a_degenerate_interval()
pub fn r_test_zero_point_forecast_does_not_produce_a_degenerate_interval() -> pyo3::PyResult<()> { todo!("port tests/test_conformal_qrc.py::test_zero_point_forecast_does_not_produce_a_degenerate_interval") }

