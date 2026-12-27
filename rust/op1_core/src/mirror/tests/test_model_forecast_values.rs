//! MIRROR of `tests/test_model_forecast_values.py`.
//! Every model attempt must record the forecast it produced.
//! 
//! ``ForecastResult.forecasts`` holds only the **winner's** value per
//! variable/horizon, so before this change a model's own prediction was
//! unrecoverable from a completed run. Two consumers were broken by that gap:
//! 
//! * ``compute_bma_between_model_std`` read the aggregate dict inside its
//!   per-model loop, so every model received the same number and the
//!   between-model variance was an exact ``0.0`` -- the ``"rmse+bma"`` interval
//!   source was unreachable;
//! * ``ensemble_weights`` was computed and could never multiply anything.
//! 
//! ``ModelMetrics.forecast`` closes the gap at its source. These tests pin the
//! contract: the field exists, the slicing rule is right, and a real run populates
//! it for every model attempt.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// A record that never ran carries no forecast, and says so with ``{}``.
/// python: def test_forecast_field_defaults_empty()
pub fn r_test_forecast_field_defaults_empty() -> pyo3::PyResult<()> { todo!("port tests/test_model_forecast_values.py::test_forecast_field_defaults_empty") }

/// The default must not be a shared mutable dict.
/// python: def test_forecast_field_is_independent_per_instance()
pub fn r_test_forecast_field_is_independent_per_instance() -> pyo3::PyResult<()> { todo!("port tests/test_model_forecast_values.py::test_forecast_field_is_independent_per_instance") }

/// A failed model returns ``None`` and must yield no forecast, not NaNs.
/// python: def test_horizon_values_none_is_empty()
pub fn r_test_horizon_values_none_is_empty() -> pyo3::PyResult<()> { todo!("port tests/test_model_forecast_values.py::test_horizon_values_none_is_empty") }

/// A full-length array is sliced at 1/5/21/252 (1-indexed horizons).
/// python: def test_horizon_values_slices_each_horizon()
pub fn r_test_horizon_values_slices_each_horizon() -> pyo3::PyResult<()> { todo!("port tests/test_model_forecast_values.py::test_horizon_values_slices_each_horizon") }

/// A short forecast uses its final value rather than raising or returning NaN.
/// python: def test_horizon_values_short_array_clamps_to_last()
pub fn r_test_horizon_values_short_array_clamps_to_last() -> pyo3::PyResult<()> { todo!("port tests/test_model_forecast_values.py::test_horizon_values_short_array_clamps_to_last") }

/// python: def test_horizon_values_empty_array_is_empty()
pub fn r_test_horizon_values_empty_array_is_empty() -> pyo3::PyResult<()> { todo!("port tests/test_model_forecast_values.py::test_horizon_values_empty_array_is_empty") }

/// A real run records a forecast on each fitted model, and they disagree.
/// python: def test_run_forecasting_populates_forecast_for_every_attempt()
pub fn r_test_run_forecasting_populates_forecast_for_every_attempt() -> pyo3::PyResult<()> { todo!("port tests/test_model_forecast_values.py::test_run_forecasting_populates_forecast_for_every_attempt") }

/// Checkpoints in cache/ may predate or postdate the field; both must load.
/// python: def test_forecast_field_survives_pickle_roundtrip()
pub fn r_test_forecast_field_survives_pickle_roundtrip() -> pyo3::PyResult<()> { todo!("port tests/test_model_forecast_values.py::test_forecast_field_survives_pickle_roundtrip") }

/// HAR-RV must produce a forecast and a metrics record.
/// python: def test_har_rv_actually_runs_and_registers()
pub fn r_test_har_rv_actually_runs_and_registers() -> pyo3::PyResult<()> { todo!("port tests/test_model_forecast_values.py::test_har_rv_actually_runs_and_registers") }

