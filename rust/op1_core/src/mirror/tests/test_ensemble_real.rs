//! MIRROR of `tests/test_ensemble_real.py`.
//! The ensemble must actually be an ensemble.
//! 
//! Two findings from `RESEARCH_STATE.md`, both verified by execution before the fix:
//! 
//! **F02** — `compute_bma_between_model_std` read `forecasts.get(variable)` *inside*
//! its per-model loop. That dict holds only the cascade winner's value, so every model
//! was assigned the identical number, `sum(w*(fc-mu)^2)` was exactly `0`, and the
//! function returned `0.0` for every input. Measured: two fitted models with RMSE 1.0
//! and 3.0 returned `0.0` for a forecast of `110.0` **and** for `999.0` — the result
//! did not depend on the forecast at all. The `"rmse+bma"` interval source was
//! therefore unreachable.
//! 
//! **F03** — `ensemble_weights` was computed, then blended through IC calibration,
//! prediction-log feedback, survival-mode blending and regime blending, and never
//! multiplied a forecast. `aggregate_forecasts` copied the winner's values; the one
//! per-variable weight use was an `ensemble_weight=` display field.
//! 
//! These tests pin the corrected behaviour, and the negative controls are the point:
//! each one states what a *wrong* implementation would have returned.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _m(name, var, rmse, forecast)
pub fn r__m() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::_m") }

/// The exact case that returned 0.0 before the fix.
/// python: def test_disagreeing_models_produce_nonzero_bma()
pub fn r_test_disagreeing_models_produce_nonzero_bma() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_disagreeing_models_produce_nonzero_bma") }

/// The cap at 3x the median RMSE bounds the term, and it does bind here.
/// python: def test_bma_respects_the_median_rmse_cap()
pub fn r_test_bma_respects_the_median_rmse_cap() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_bma_respects_the_median_rmse_cap") }

/// The fix's signature: changing the aggregate forecast cannot move the result.
/// python: def test_bma_no_longer_reads_the_aggregate_dict()
pub fn r_test_bma_no_longer_reads_the_aggregate_dict() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_bma_no_longer_reads_the_aggregate_dict") }

/// One model has no between-model variance to speak of.
/// python: def test_bma_is_zero_for_a_single_model()
pub fn r_test_bma_is_zero_for_a_single_model() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_bma_is_zero_for_a_single_model") }

/// python: def test_bma_is_zero_when_models_agree_exactly()
pub fn r_test_bma_is_zero_when_models_agree_exactly() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_bma_is_zero_when_models_agree_exactly") }

/// A model whose error was never measured must not vote.
/// python: def test_bma_ignores_models_with_unmeasured_error()
pub fn r_test_bma_ignores_models_with_unmeasured_error() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_bma_ignores_models_with_unmeasured_error") }

/// A metric for a different variable must not contribute.
/// python: def test_bma_ignores_other_variables_metrics()
pub fn r_test_bma_ignores_other_variables_metrics() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_bma_ignores_other_variables_metrics") }

/// A record with no recorded forecast behaves as one model, not a crash.
/// python: def test_bma_missing_forecast_field_is_safe()
pub fn r_test_bma_missing_forecast_field_is_safe() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_bma_missing_forecast_field_is_safe") }

/// python: def _two_model_result()
pub fn r__two_model_result() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::_two_model_result") }

/// Opt-out must be exactly the winner's value -- the non-destruction guarantee.
/// python: def test_weights_none_reproduces_the_old_behaviour()
pub fn r_test_weights_none_reproduces_the_old_behaviour() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_weights_none_reproduces_the_old_behaviour") }

/// 0.75*100 + 0.25*130 = 107.5, versus the winner's 110.0.
/// python: def test_weights_apply_a_weighted_mean()
pub fn r_test_weights_apply_a_weighted_mean() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_weights_apply_a_weighted_mean") }

/// A weight for a model with no forecast for this variable cannot drag the mean.
/// python: def test_weights_are_normalised_over_models_present()
pub fn r_test_weights_are_normalised_over_models_present() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_weights_are_normalised_over_models_present") }

/// With only one model there is nothing to average; the winner stands.
/// python: def test_single_model_is_not_averaged()
pub fn r_test_single_model_is_not_averaged() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_single_model_is_not_averaged") }

/// Same rule as BMA: an unmeasured error does not vote.
/// python: def test_nan_rmse_model_excluded_from_the_weighted_mean()
pub fn r_test_nan_rmse_model_excluded_from_the_weighted_mean() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_nan_rmse_model_excluded_from_the_weighted_mean") }

/// The 1d online-state blend keeps its meaning: applied to whatever produced the point.
/// python: def test_forward_pass_blend_still_applies_after_weighting()
pub fn r_test_forward_pass_blend_still_applies_after_weighting() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_forward_pass_blend_still_applies_after_weighting") }

/// If every model says the same thing, weighting cannot change it.
/// python: def test_fully_agreeing_models_are_unaffected_by_weights()
pub fn r_test_fully_agreeing_models_are_unaffected_by_weights() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_fully_agreeing_models_are_unaffected_by_weights") }

/// Weights requested but nothing to weight: the winner's value survives.
/// python: def test_no_metric_records_leaves_forecasts_untouched()
pub fn r_test_no_metric_records_leaves_forecasts_untouched() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_no_metric_records_leaves_forecasts_untouched") }

/// Guard the specific expression: `rmse is None or isnan(rmse)` excludes only nan/None.
/// python: def test_math_nan_check_is_not_defeated_by_mae()
pub fn r_test_math_nan_check_is_not_defeated_by_mae() -> pyo3::PyResult<()> { todo!("port tests/test_ensemble_real.py::test_math_nan_check_is_not_defeated_by_mae") }

