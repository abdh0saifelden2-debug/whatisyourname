//! MIRROR of `tests/test_model_run_log.py`.
//! Tests for the structured model-run log.
//! 
//! The value of this module is that model outcomes become queryable instead of
//! being trapped in log strings, so the tests check exactly that: failures are
//! findable, timings aggregate, and a damaged file does not lose good records.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def log_path(tmp_path)
pub fn r_log_path() -> pyo3::PyResult<()> { todo!("port tests/test_model_run_log.py::log_path") }

/// python: def test_record_and_read_roundtrip(log_path)
pub fn r_test_record_and_read_roundtrip() -> pyo3::PyResult<()> { todo!("port tests/test_model_run_log.py::test_record_and_read_roundtrip") }

/// The whole point: 'which models failed?' must be a filter, not a regex.
/// python: def test_failures_are_queryable(log_path)
pub fn r_test_failures_are_queryable() -> pyo3::PyResult<()> { todo!("port tests/test_model_run_log.py::test_failures_are_queryable") }

/// python: def test_summarise_aggregates_per_model(log_path)
pub fn r_test_summarise_aggregates_per_model() -> pyo3::PyResult<()> { todo!("port tests/test_model_run_log.py::test_summarise_aggregates_per_model") }

/// A crash mid-append must cost one line, not the whole file.
/// python: def test_a_torn_line_does_not_lose_earlier_records(log_path)
pub fn r_test_a_torn_line_does_not_lose_earlier_records() -> pyo3::PyResult<()> { todo!("port tests/test_model_run_log.py::test_a_torn_line_does_not_lose_earlier_records") }

/// python: def test_missing_file_is_empty_not_an_error(log_path)
pub fn r_test_missing_file_is_empty_not_an_error() -> pyo3::PyResult<()> { todo!("port tests/test_model_run_log.py::test_missing_file_is_empty_not_an_error") }

/// Measurement must not be able to abort a run.
/// python: def test_unwritable_path_never_raises(tmp_path)
pub fn r_test_unwritable_path_never_raises() -> pyo3::PyResult<()> { todo!("port tests/test_model_run_log.py::test_unwritable_path_never_raises") }

/// summarise() stores nan for unmeasured; a nan must survive as nan.
/// python: def test_nan_metric_does_not_become_zero(tmp_path, log_path)
pub fn r_test_nan_metric_does_not_become_zero() -> pyo3::PyResult<()> { todo!("port tests/test_model_run_log.py::test_nan_metric_does_not_become_zero") }

/// python: def test_clear_removes_the_file(log_path)
pub fn r_test_clear_removes_the_file() -> pyo3::PyResult<()> { todo!("port tests/test_model_run_log.py::test_clear_removes_the_file") }

/// python: def test_appends_are_valid_json_lines(log_path)
pub fn r_test_appends_are_valid_json_lines() -> pyo3::PyResult<()> { todo!("port tests/test_model_run_log.py::test_appends_are_valid_json_lines") }

