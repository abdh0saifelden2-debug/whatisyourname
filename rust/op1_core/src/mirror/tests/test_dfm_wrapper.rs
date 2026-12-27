//! MIRROR of `tests/test_dfm_wrapper.py`.
//! R98: the Dynamic Factor Model must be reachable from the forward pass.
//! 
//! `fit_dynamic_factor` (132 LOC) is a working multi-variable DFM -- measured `fitted=True`,
//! RMSE 15.77, real forecasts -- but it was called by nothing, because the forward pass
//! consumes `BaseModelWrapper` objects that answer `predict(state_t)` one step at a time
//! while `fit_dynamic_factor` does a BATCH fit and returns a whole horizon.
//! 
//! `DFMWrapper` is the adapter. Without it the DFM could not participate no matter how
//! correct it was, which is why "wire the result through" was not a one-line change.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _frame(n, seed)
pub fn r__frame() -> pyo3::PyResult<()> { todo!("port tests/test_dfm_wrapper.py::_frame") }

/// python: def test_the_wrapper_fits_on_a_multivariate_frame()
pub fn r_test_the_wrapper_fits_on_a_multivariate_frame() -> pyo3::PyResult<()> { todo!("port tests/test_dfm_wrapper.py::test_the_wrapper_fits_on_a_multivariate_frame") }

/// The forward pass contract is ONE step; a whole-horizon array would break it.
/// python: def test_predict_returns_one_finite_step()
pub fn r_test_predict_returns_one_finite_step() -> pyo3::PyResult<()> { todo!("port tests/test_dfm_wrapper.py::test_predict_returns_one_finite_step") }

/// A DFM on a random walk must not diverge: a wild value means the adapter is wrong.
/// python: def test_the_forecast_is_close_to_the_last_observation()
pub fn r_test_the_forecast_is_close_to_the_last_observation() -> pyo3::PyResult<()> { todo!("port tests/test_dfm_wrapper.py::test_the_forecast_is_close_to_the_last_observation") }

/// python: def test_update_appends_and_does_not_fail()
pub fn r_test_update_appends_and_does_not_fail() -> pyo3::PyResult<()> { todo!("port tests/test_dfm_wrapper.py::test_update_appends_and_does_not_fail") }

/// A one-series DFM is unidentified; the wiring guard must skip it.
/// python: def test_a_single_column_frame_is_not_offered()
pub fn r_test_a_single_column_frame_is_not_offered() -> pyo3::PyResult<()> { todo!("port tests/test_dfm_wrapper.py::test_a_single_column_frame_is_not_offered") }

/// Pre-fix this was the whole defect: nothing constructed it, so it never ran.
/// python: def test_the_wrapper_reaches_the_model_bank()
pub fn r_test_the_wrapper_reaches_the_model_bank() -> pyo3::PyResult<()> { todo!("port tests/test_dfm_wrapper.py::test_the_wrapper_reaches_the_model_bank") }

/// A silent fallback would report the last close and look like a flat model.
/// python: def test_predict_uses_the_batch_forecast_not_the_fallback()
pub fn r_test_predict_uses_the_batch_forecast_not_the_fallback() -> pyo3::PyResult<()> { todo!("port tests/test_dfm_wrapper.py::test_predict_uses_the_batch_forecast_not_the_fallback") }

