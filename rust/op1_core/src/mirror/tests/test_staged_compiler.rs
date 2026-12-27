//! MIRROR of `tests/test_staged_compiler.py`.
//! The staged compiler must supervise one continuous loop.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def test_resume_uses_progress_index(tmp_path)
pub fn r_test_resume_uses_progress_index() -> pyo3::PyResult<()> { todo!("port tests/test_staged_compiler.py::test_resume_uses_progress_index") }

/// python: def test_resume_after_completed_checkpoint_advances_one(tmp_path)
pub fn r_test_resume_after_completed_checkpoint_advances_one() -> pyo3::PyResult<()> { todo!("port tests/test_staged_compiler.py::test_resume_after_completed_checkpoint_advances_one") }

/// python: def test_resume_without_anything(tmp_path)
pub fn r_test_resume_without_anything() -> pyo3::PyResult<()> { todo!("port tests/test_staged_compiler.py::test_resume_without_anything") }

/// python: def test_resume_at_end(tmp_path)
pub fn r_test_resume_at_end() -> pyo3::PyResult<()> { todo!("port tests/test_staged_compiler.py::test_resume_at_end") }

/// python: def test_frequency_mode_is_not_executed_twice()
pub fn r_test_frequency_mode_is_not_executed_twice() -> pyo3::PyResult<()> { todo!("port tests/test_staged_compiler.py::test_frequency_mode_is_not_executed_twice") }

/// python: def test_supervisor_does_not_restart_per_stage()
pub fn r_test_supervisor_does_not_restart_per_stage() -> pyo3::PyResult<()> { todo!("port tests/test_staged_compiler.py::test_supervisor_does_not_restart_per_stage") }

/// python: def test_runner_timeouts_are_advisory()
pub fn r_test_runner_timeouts_are_advisory() -> pyo3::PyResult<()> { todo!("port tests/test_staged_compiler.py::test_runner_timeouts_are_advisory") }

/// A corrupt progress file resets every prior stage's results, so the
/// python: def test_load_progress_reports_a_corrupt_file(tmp_path, capsys)
pub fn r_test_load_progress_reports_a_corrupt_file() -> pyo3::PyResult<()> { todo!("port tests/test_staged_compiler.py::test_load_progress_reports_a_corrupt_file") }

/// python: def test_load_progress_returns_saved_progress(tmp_path, capsys)
pub fn r_test_load_progress_returns_saved_progress() -> pyo3::PyResult<()> { todo!("port tests/test_staged_compiler.py::test_load_progress_returns_saved_progress") }

/// python: def test_load_progress_absent_file_is_silent(tmp_path, capsys)
pub fn r_test_load_progress_absent_file_is_silent() -> pyo3::PyResult<()> { todo!("port tests/test_staged_compiler.py::test_load_progress_absent_file_is_silent") }

