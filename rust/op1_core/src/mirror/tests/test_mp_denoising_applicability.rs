//! MIRROR of `tests/test_mp_denoising_applicability.py`.
//! MP denoising is INAPPLICABLE to the six-proxy columns — measured, not assumed (R10/F33).
//! 
//! The question this settles
//! -------------------------
//! `_marchenko_pastur_clean` was called once, its result discarded, and a `six_proxy_mp_cleaned = 1.0`
//! flag set to claim the denoising had happened. Three readings were possible:
//! 
//! 1. "computed then discarded" (the original F08 reading) — fix by wiring the result through;
//! 2. "an unwired improvement" — fix by applying the cleaned values to the variables;
//! 3. "inapplicable to this data" — fix by saying so and not computing it.
//! 
//! **Measured: (3).** `six_proxy_*` columns are per-company scalars written with
//! `pd.Series(value, index=cache.index)`, i.e. broadcast down every row. On a real `ch_six` run,
//! **9 of 11 columns are constant**; only the two Amihud columns vary. A correlation between
//! constant columns is 0/0, so:
//! 
//! * `np.corrcoef` returns **NaN** (measured: 117 NaN entries in an 11x11 matrix);
//! * `eigvalsh` then raises `LinAlgError: Eigenvalues did not converge`, which the denoiser's own
//!   `except` swallows, returning `np.corrcoef(...)` presumably at full noise.
//! 
//! Denoising cannot recover signal from columns with no cross-sectional variance, so (1) and (2)
//! are both wrong and the honest fix is to stop computing it and state why.
//! 
//! Why the geometry tests use synthetic matrices
//! ---------------------------------------------
//! The repository's committed cache is a US company's data, and `compute_six_proxies` early-returns
//! unless `market_id == "ch_six"` (measured: `computed=False, cols_added=0` for `us_sec_edgar`;
//! `computed=True, n_proxies=7` for `ch_six`). So the MP branch is only reachable for a Swiss
//! profile, and the constant-column geometry is reproduced here from the same broadcast pattern
//! rather than by inventing a Swiss cache.
//! 
//! The last three tests, however, **execute the real call-site branch** rather than reproducing its
//! arithmetic. Reachability does not need a Swiss *cache*: `compute_six_proxies` accepts an
//! `insider_source` (its only fetch) and reaches the MP block whenever the frame carries >=3
//! `six_proxy_*` float columns with >=10 non-null rows, so a small hand-built frame plus a Swiss
//! `market_id` is enough. That distinction matters: a test that re-implements the guard can pass
//! while the guard is broken.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// A proxy matrix in the shape the real feature set produces.
/// python: def _broadcast_style_matrix(rows, n_varying, n_constant)
pub fn r__broadcast_style_matrix() -> pyo3::PyResult<()> { todo!("port tests/test_mp_denoising_applicability.py::_broadcast_style_matrix") }

/// The premise: a correlation matrix over broadcast scalars contains NaN.
/// python: def test_constant_columns_make_the_correlation_undefined()
pub fn r_test_constant_columns_make_the_correlation_undefined() -> pyo3::PyResult<()> { todo!("port tests/test_mp_denoising_applicability.py::test_constant_columns_make_the_correlation_undefined") }

/// Only the varying columns could ever support a correlation-based method.
/// python: def test_the_real_feature_set_is_mostly_constant()
pub fn r_test_the_real_feature_set_is_mostly_constant() -> pyo3::PyResult<()> { todo!("port tests/test_mp_denoising_applicability.py::test_the_real_feature_set_is_mostly_constant") }

/// `_marchenko_pastur_clean` does not raise on the NaN matrix — it returns *something*.
/// python: def test_denoiser_swallows_the_eigenvalue_failure()
pub fn r_test_denoiser_swallows_the_eigenvalue_failure() -> pyo3::PyResult<()> { todo!("port tests/test_mp_denoising_applicability.py::test_denoiser_swallows_the_eigenvalue_failure") }

/// The positive control: with real variation the issue is the *output shape*, not failure.
/// python: def test_denoiser_handles_a_fully_varying_matrix()
pub fn r_test_denoiser_handles_a_fully_varying_matrix() -> pyo3::PyResult<()> { todo!("port tests/test_mp_denoising_applicability.py::test_denoiser_handles_a_fully_varying_matrix") }

/// The documented two-shape defect: `(T,N)` from the early exit, `(N,N)` from the fitted path.
/// python: def test_the_shape_is_inconsistent_between_branches()
pub fn r_test_the_shape_is_inconsistent_between_branches() -> pyo3::PyResult<()> { todo!("port tests/test_mp_denoising_applicability.py::test_the_shape_is_inconsistent_between_branches") }

/// The call site skips when fewer than 3 columns vary; these are exactly those cases.
/// python: def test_a_matrix_below_the_variation_threshold_is_what_the_call_site_skips(n_varying)
pub fn r_test_a_matrix_below_the_variation_threshold_is_what_the_call_site_skips() -> pyo3::PyResult<()> { todo!("port tests/test_mp_denoising_applicability.py::test_a_matrix_below_the_variation_threshold_is_what_the_call_site_skips") }

/// A frame that reaches the MP block: a Swiss round of inputs with constant proxy columns.
/// python: def _mp_reachable_frame(rows, n_proxy)
pub fn r__mp_reachable_frame() -> pyo3::PyResult<()> { todo!("port tests/test_mp_denoising_applicability.py::_mp_reachable_frame") }

/// Run the real function with a Swiss profile and return its log messages.
/// python: def _capture_six_proxy_logs(monkeypatch, frame)
pub fn r__capture_six_proxy_logs() -> pyo3::PyResult<()> { todo!("port tests/test_mp_denoising_applicability.py::_capture_six_proxy_logs") }

/// R33 shipped "report the skip with the count"; this executes that report.
/// python: def test_the_real_call_site_reports_the_skip_with_its_count(monkeypatch)
pub fn r_test_the_real_call_site_reports_the_skip_with_its_count() -> pyo3::PyResult<()> { todo!("port tests/test_mp_denoising_applicability.py::test_the_real_call_site_reports_the_skip_with_its_count") }

/// The point of the fix: no meaningless NxN computation on a constant feature set.
/// python: def test_the_call_site_does_not_compute_a_matrix_when_nothing_varies(monkeypatch)
pub fn r_test_the_call_site_does_not_compute_a_matrix_when_nothing_varies() -> pyo3::PyResult<()> { todo!("port tests/test_mp_denoising_applicability.py::test_the_call_site_does_not_compute_a_matrix_when_nothing_varies") }

/// The guard must not be a blanket switch-off: with varying columns the denoiser runs.
/// python: def test_the_call_site_still_evaluates_when_the_columns_do_vary(monkeypatch)
pub fn r_test_the_call_site_still_evaluates_when_the_columns_do_vary() -> pyo3::PyResult<()> { todo!("port tests/test_mp_denoising_applicability.py::test_the_call_site_still_evaluates_when_the_columns_do_vary") }

