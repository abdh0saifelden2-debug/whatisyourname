//! MIRROR of `tests/test_vae_fallback_without_torch.py`.
//! The VAE pass must degrade to BayesianRidge when torch is absent (R25).
//! 
//! The hole this fills
//! -------------------
//! `tests/test_vae_imputer.py::TestVAETrainAndImpute` calls `self.skipTest("torch not available")`
//! in `setUp`, so the **whole class** is skipped in CI — 14 tests, including every test of the
//! VAE model and of its fallback. `torch==2.10.0` is declared in `requirements.txt` but no CI
//! workflow installs it, so those tests do not run anywhere.
//! 
//! Two of those skips are legitimate (they exercise the torch model itself). But the class-level
//! skip also swallowed the **fallback** tests, and the fallback is exactly the code that must
//! work when torch is missing — the situation CI is permanently in.
//! 
//! Measured while writing this: calling `train_and_impute_vae` without torch **raises
//! `ModuleNotFoundError`** rather than falling back. That is fine, because production does not
//! call it blind: `estimator._run_pass2_vae` checks `_check_torch_available()` first and routes to
//! BayesianRidge with a warning. So the *guarded* path is the one that needs a test, and it had
//! none.
//! 
//! What this does NOT claim
//! -----------------------
//! It does not make the VAE model itself tested. Those 11 tests need torch and remain skipped;
//! this file covers the branch CI can actually execute.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// A cache-shaped frame with gaps in `revenue` and usable feature columns.
/// python: def _frame(n)
pub fn r__frame() -> pyo3::PyResult<()> { todo!("port tests/test_vae_fallback_without_torch.py::_frame") }

/// `_check_torch_available` must agree with reality, because the fallback keys off it.
/// python: def test_torch_availability_is_reported_truthfully()
pub fn r_test_torch_availability_is_reported_truthfully() -> pyo3::PyResult<()> { todo!("port tests/test_vae_fallback_without_torch.py::test_torch_availability_is_reported_truthfully") }

/// Without torch, `_run_pass2_vae` must return False and still fill the gaps.
/// python: def test_pass2_vae_falls_back_to_bayesian_ridge_without_torch(caplog)
pub fn r_test_pass2_vae_falls_back_to_bayesian_ridge_without_torch() -> pyo3::PyResult<()> { todo!("port tests/test_vae_fallback_without_torch.py::test_pass2_vae_falls_back_to_bayesian_ridge_without_torch") }

/// `skipped` must exist and carry a reason, or coverage overstates its own completeness.
/// python: def test_estimation_coverage_records_skips_not_only_successes()
pub fn r_test_estimation_coverage_records_skips_not_only_successes() -> pyo3::PyResult<()> { todo!("port tests/test_vae_fallback_without_torch.py::test_estimation_coverage_records_skips_not_only_successes") }

