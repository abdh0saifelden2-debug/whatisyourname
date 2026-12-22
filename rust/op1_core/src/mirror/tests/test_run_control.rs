//! MIRROR of `tests/test_run_control.py`.
//! Run control must spawn detached and observe only through telemetry.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _isolate(tmp_path, monkeypatch)
pub fn r__isolate() -> pyo3::PyResult<()> { todo!("port tests/test_run_control.py::_isolate") }

/// python: def test_format_elapsed()
pub fn r_test_format_elapsed() -> pyo3::PyResult<()> { todo!("port tests/test_run_control.py::test_format_elapsed") }

/// python: def test_progress_fraction_does_not_mix_scales()
pub fn r_test_progress_fraction_does_not_mix_scales() -> pyo3::PyResult<()> { todo!("port tests/test_run_control.py::test_progress_fraction_does_not_mix_scales") }

/// python: def test_status_is_idle_without_telemetry(tmp_path, monkeypatch)
pub fn r_test_status_is_idle_without_telemetry() -> pyo3::PyResult<()> { todo!("port tests/test_run_control.py::test_status_is_idle_without_telemetry") }

/// python: def test_start_run_spawns_a_real_process_and_refuses_a_second(tmp_path, monkeypatch)
pub fn r_test_start_run_spawns_a_real_process_and_refuses_a_second() -> pyo3::PyResult<()> { todo!("port tests/test_run_control.py::test_start_run_spawns_a_real_process_and_refuses_a_second") }

/// python: def test_stale_state_when_pid_is_gone(tmp_path, monkeypatch)
pub fn r_test_stale_state_when_pid_is_gone() -> pyo3::PyResult<()> { todo!("port tests/test_run_control.py::test_stale_state_when_pid_is_gone") }

/// python: def test_stop_without_a_run(tmp_path, monkeypatch)
pub fn r_test_stop_without_a_run() -> pyo3::PyResult<()> { todo!("port tests/test_run_control.py::test_stop_without_a_run") }

/// python: def test_dashboard_pid_is_not_used_for_run_state(tmp_path, monkeypatch)
pub fn r_test_dashboard_pid_is_not_used_for_run_state() -> pyo3::PyResult<()> { todo!("port tests/test_run_control.py::test_dashboard_pid_is_not_used_for_run_state") }

