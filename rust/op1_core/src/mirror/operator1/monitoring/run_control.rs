//! MIRROR of `operator1/monitoring/run_control.py`.
//! Start, stop and observe a pipeline run without owning its lifetime.
//! 
//! The dashboard must survive the pipeline, and the pipeline must survive the
//! dashboard.  The only way to get both is to make the process relationship
//! one-directional: the dashboard spawns the pipeline in its own session and
//! then never touches it again, reading progress from
//! :mod:`operator1.monitoring.stage_events` instead of from a pipe.
//! 
//! Why not ``asyncio.create_subprocess_exec`` in the UI handler: the stdout
//! pipe is only drained while the browser session is alive.  Refresh the page
//! and the reader stops, the 64 KiB pipe buffer fills, and the pipeline blocks
//! on ``write()`` forever -- which looks exactly like a crash.
//! 
//! ``start_new_session=True`` (``setsid`` on POSIX) is what makes the child
//! survive Ctrl+C on the dashboard terminal and ``systemctl restart`` of the
//! dashboard unit.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _reap()
pub fn r__reap() -> pyo3::PyResult<()> { todo!("port operator1/monitoring/run_control.py::_reap") }

/// python: def _safe_id(run_id)
pub fn r__safe_id() -> pyo3::PyResult<()> { todo!("port operator1/monitoring/run_control.py::_safe_id") }

/// python: def _age(seconds)
pub fn r__age() -> pyo3::PyResult<()> { todo!("port operator1/monitoring/run_control.py::_age") }

/// Human-readable duration for the UI (``1h 04m``, ``12m 30s``, ``8s``).
/// python: def format_elapsed(seconds)
pub fn r_format_elapsed() -> pyo3::PyResult<()> { todo!("port operator1/monitoring/run_control.py::format_elapsed") }

/// Spawn *cmd* fully detached.  Returns immediately.
/// python: def start_run(cmd, run_id, company, market, cwd)
pub fn r_start_run() -> pyo3::PyResult<()> { todo!("port operator1/monitoring/run_control.py::start_run") }

/// Terminate the recorded run: SIGTERM, wait, SIGKILL.
/// python: def stop_run(grace_s)
pub fn r_stop_run() -> pyo3::PyResult<()> { todo!("port operator1/monitoring/run_control.py::stop_run") }

/// Merge telemetry into a single dict the UI can render.
/// python: def status(include_events)
pub fn r_status() -> pyo3::PyResult<()> { todo!("port operator1/monitoring/run_control.py::status") }

/// 0..1 for the progress bar, or ``None`` when no honest number exists.
/// python: def progress_fraction(st)
pub fn r_progress_fraction() -> pyo3::PyResult<()> { todo!("port operator1/monitoring/run_control.py::progress_fraction") }

