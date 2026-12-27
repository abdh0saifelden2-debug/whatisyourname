//! MIRROR of `tests/test_crash_traceback_in_run_log.py`.
//! An uncaught crash must leave its stack in the DURABLE run log (R129).
//! 
//! `cache/pipeline_run.md` is the file `main.py::_finalize_log` tells the user
//! "Log saved to". Measured before this guard: after a crash it contained
//! 
//!     INFO    | operator1.main | run outcome: ValueError: boom in pipeline
//!     ```
//!     **Log saved to:** pipeline_run.md
//! 
//! — the message, **zero** `Traceback` lines. The stack went to stderr via the
//! re-raise and nowhere else, so the artifact a user reads after a failed run
//! could not say WHERE it failed.
//! 
//! Two mechanisms, both measured:
//! 
//! 1. The `except BaseException` in `main.py`'s `__main__` block recorded only
//!    `f"{type(exc).__name__}: {exc}"` and re-raised, so Python's default
//!    excepthook printed the traceback outside the logging system.
//! 2. `operator1.logging_setup.install_traceback_hook` exists for exactly this
//!    job — its docstring says "Entry points call it explicitly" — and **no entry
//!    point calls it**. Even if one did, `_finalize_log()` runs in the `finally`
//!    and closes the markdown fence *before* the exception leaves the frame, so
//!    the hook (which fires at interpreter exit) would append after the fence.
//! 
//! The fix logs with `exc_info=` inside the `except`, which is the only placement
//! that lands the stack inside the fenced block. These tests reproduce the whole
//! shape in a subprocess so they measure the artifact, not the source.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _run(tmp_path)
pub fn r__run() -> pyo3::PyResult<()> { todo!("port tests/test_crash_traceback_in_run_log.py::_run") }

/// Run a driver that already exists. Same PYTHONPATH care as :func:`_run`.
/// python: def _run_pre(tmp_path, driver, md)
pub fn r__run_pre() -> pyo3::PyResult<()> { todo!("port tests/test_crash_traceback_in_run_log.py::_run_pre") }

/// The property: a crashed run's log file contains the traceback.
/// python: def test_the_crash_stack_reaches_the_durable_log(tmp_path)
pub fn r_test_the_crash_stack_reaches_the_durable_log() -> pyo3::PyResult<()> { todo!("port tests/test_crash_traceback_in_run_log.py::test_the_crash_stack_reaches_the_durable_log") }

/// Not just present — the fenced markdown code block must contain it.
/// python: def test_the_stack_lands_inside_the_fenced_block(tmp_path)
pub fn r_test_the_stack_lands_inside_the_fenced_block() -> pyo3::PyResult<()> { todo!("port tests/test_crash_traceback_in_run_log.py::test_the_stack_lands_inside_the_fenced_block") }

/// Proves the test can fail: the pre-fix shape has no stack.
/// python: def test_the_repro_without_exc_info_loses_the_stack(tmp_path)
pub fn r_test_the_repro_without_exc_info_loses_the_stack() -> pyo3::PyResult<()> { todo!("port tests/test_crash_traceback_in_run_log.py::test_the_repro_without_exc_info_loses_the_stack") }

/// The source check, as a backstop to the executed one above.
/// python: def test_main_logs_the_crash_with_exc_info()
pub fn r_test_main_logs_the_crash_with_exc_info() -> pyo3::PyResult<()> { todo!("port tests/test_crash_traceback_in_run_log.py::test_main_logs_the_crash_with_exc_info") }

/// R130: the header must survive the first log record.
/// python: def test_the_real_setup_logging_keeps_the_markdown_header(tmp_path)
pub fn r_test_the_real_setup_logging_keeps_the_markdown_header() -> pyo3::PyResult<()> { todo!("port tests/test_crash_traceback_in_run_log.py::test_the_real_setup_logging_keeps_the_markdown_header") }

