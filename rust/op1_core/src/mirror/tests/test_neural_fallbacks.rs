//! MIRROR of `tests/test_neural_fallbacks.py`.
//! The neural models' fallbacks must say why they substituted (M10).
//! 
//! Research + comparison: `plans/m10-lstm-transformer-plan.md`. Donors: Qlib
//! `contrib/model/pytorch_lstm.py` / `pytorch_transformer.py` (early stopping, gradient
//! clipping — reported as *already borrowed* by the ledger).
//! 
//! ## SCOPE LIMIT, stated before any assertion
//! 
//! **Torch is not installed in this environment** (`torch` and `torch.nn` both ABSENT,
//! measured). Every neural path therefore takes its `ImportError` branch. So nothing here
//! asserts anything about network weights, early stopping or gradient clipping: those are
//! **unverifiable here**, and claiming them would be inference dressed as measurement.
//! 
//! What *is* verifiable — and what this file covers — is the contract and the fallbacks, which
//! is all that actually executes on this machine.
//! 
//! ## The two defects
//! 
//! 1. **The reason was discarded.** `fit_lstm` built a `ModelMetrics` with
//!    `error="PyTorch not installed"` and then returned `_fit_linear_fallback(...)`, a
//!    *different* object whose `error` was `None`. Measured before the fix:
//!    `model_name='gradient_boosting'`, `fitted=True`, `error=None` — indistinguishable from a
//!    genuine GradientBoosting model.
//! 2. **`_ar_models` contained two names nothing emits.** It listed
//!    `"lstm_fallback_gbm"` / `"lstm_fallback_lr"` while the fallback actually emits
//!    `"gradient_boosting"` / `"linear_regression"`. Measured by grep: each literal matched
//!    **only** that set entry. So a variable won by the fallback was silently excluded from
//!    long-horizon tree dispatch, while plain `"lstm"` — an attempt that cannot succeed without
//!    torch — was included. (This is F09's class again: a list that looks like a mechanism and
//!    matches nothing.)
//! 
//! Two readings of mine were **retracted** at the comparison step: that `fit_transformer`
//! breaks the `fit_*` contract (its `ForecastResult` is the tested contract), and that
//! `fit_batched_lstm` was inconsistent (its `{}` correctly means "no forecasts").
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _series(n, seed)
pub fn r__series() -> pyo3::PyResult<()> { todo!("port tests/test_neural_fallbacks.py::_series") }

/// `error` must name PyTorch, not be None, when the network could not run.
/// python: def test_lstm_records_why_it_fell_back()
pub fn r_test_lstm_records_why_it_fell_back() -> pyo3::PyResult<()> { todo!("port tests/test_neural_fallbacks.py::test_lstm_records_why_it_fell_back") }

/// The reason must reach the `ForecastResult` the caller actually receives.
/// python: def test_transformer_records_why_it_fell_back()
pub fn r_test_transformer_records_why_it_fell_back() -> pyo3::PyResult<()> { todo!("port tests/test_neural_fallbacks.py::test_transformer_records_why_it_fell_back") }

/// Pins the actual contract. My first reading called this "inconsistent"; it is the
/// python: def test_transformer_returns_a_forecast_result_not_a_tuple()
pub fn r_test_transformer_returns_a_forecast_result_not_a_tuple() -> pyo3::PyResult<()> { todo!("port tests/test_neural_fallbacks.py::test_transformer_returns_a_forecast_result_not_a_tuple") }

/// An empty dict means "no forecasts" -- not "a model ran and had nothing to say".
/// python: def test_batched_lstm_returns_empty_dict_without_torch()
pub fn r_test_batched_lstm_returns_empty_dict_without_torch() -> pyo3::PyResult<()> { todo!("port tests/test_neural_fallbacks.py::test_batched_lstm_returns_empty_dict_without_torch") }

/// `_ar_models` must list real names, not aspirational ones.
/// python: def test_ar_models_contains_the_names_the_fallbacks_emit()
pub fn r_test_ar_models_contains_the_names_the_fallbacks_emit() -> pyo3::PyResult<()> { todo!("port tests/test_neural_fallbacks.py::test_ar_models_contains_the_names_the_fallbacks_emit") }

/// `tests/test_phase6_forecasting.py` already lists the emitted names.
/// python: def test_fallback_names_match_the_repo_test_expectation()
pub fn r_test_fallback_names_match_the_repo_test_expectation() -> pyo3::PyResult<()> { todo!("port tests/test_neural_fallbacks.py::test_fallback_names_match_the_repo_test_expectation") }

/// Records WHICH environment can verify what.
/// python: def test_environment_scope_is_recorded_not_assumed()
pub fn r_test_environment_scope_is_recorded_not_assumed() -> pyo3::PyResult<()> { todo!("port tests/test_neural_fallbacks.py::test_environment_scope_is_recorded_not_assumed") }

/// `torch` is a declared dependency, so CI having it is expected, not an accident.
/// python: def test_declared_dependency_explains_the_divergence()
pub fn r_test_declared_dependency_explains_the_divergence() -> pyo3::PyResult<()> { todo!("port tests/test_neural_fallbacks.py::test_declared_dependency_explains_the_divergence") }

