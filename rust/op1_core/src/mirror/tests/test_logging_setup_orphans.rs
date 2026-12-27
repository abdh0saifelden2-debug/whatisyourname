//! MIRROR of `tests/test_logging_setup_orphans.py`.
//! Three logging helpers that nothing calls, and one false docstring (R162).
//! 
//! Measured 2026-12-20:
//! 
//! * `timed` (`:149`, ported from Qlib's `TimeInspector.logt`) — the only two textual
//!   occurrences in the whole tree are docstring examples (`logging_setup.py:168` and
//!   `model_run_log.py:29`); an AST scan finds **0 real calls**. The round-3 plan calls
//!   it "exists but is barely used" (item S4); measured, it is not used at all.
//! * `log_level` (`:183`, Qlib's `set_global_logger_level_cm`) — **0 references of any
//!   kind**. The five textual `log_level` hits are the CONFIG KEY in
//!   `global_config.yml` or docstrings. **R107's list claimed this one had "real
//!   production references" and that was wrong** (the other five items in that list
//!   genuinely do reach their functions through string-keyed `_import(...)` dispatch).
//! * `install_traceback_hook` (`:294`) — 0 callers, and its docstring said "Entry
//!   points call it explicitly", which R129 had already measured as false without
//!   correcting the text.
//! 
//! Both context managers are functionally correct — verified by execution, including
//! the restore-on-exception path and `timed` reporting on the failure path.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Fetch a module attribute by NAME.
/// python: def _fn(name)
pub fn r__fn() -> pyo3::PyResult<()> { todo!("port tests/test_logging_setup_orphans.py::_fn") }

/// Real AST call sites for `name`, excluding its own definition module.
/// python: def _call_sites(name)
pub fn r__call_sites() -> pyo3::PyResult<()> { todo!("port tests/test_logging_setup_orphans.py::_call_sites") }

/// Public callables whose own docstring records that nothing calls them.
/// python: def _zero_caller_helpers()
pub fn r__zero_caller_helpers() -> pyo3::PyResult<()> { todo!("port tests/test_logging_setup_orphans.py::_zero_caller_helpers") }

/// RECORDED: three helpers are unused. Docstring examples are not callers.
/// python: def test_every_helper_that_records_zero_callers_really_has_none()
pub fn r_test_every_helper_that_records_zero_callers_really_has_none() -> pyo3::PyResult<()> { todo!("port tests/test_logging_setup_orphans.py::test_every_helper_that_records_zero_callers_really_has_none") }

/// Checked on the SUMMARY line: the body deliberately quotes the old phrase.
/// python: def test_no_docstring_claims_entry_points_call_the_hook()
pub fn r_test_no_docstring_claims_entry_points_call_the_hook() -> pyo3::PyResult<()> { todo!("port tests/test_logging_setup_orphans.py::test_no_docstring_claims_entry_points_call_the_hook") }

/// The behaviour claim that IS true -- asserted, not assumed.
/// python: def test_log_level_restores_the_level_on_the_exception_path()
pub fn r_test_log_level_restores_the_level_on_the_exception_path() -> pyo3::PyResult<()> { todo!("port tests/test_logging_setup_orphans.py::test_log_level_restores_the_level_on_the_exception_path") }

/// Its stated point: a failing block still reports its cost.
/// python: def test_timed_reports_on_the_failure_path()
pub fn r_test_timed_reports_on_the_failure_path() -> pyo3::PyResult<()> { todo!("port tests/test_logging_setup_orphans.py::test_timed_reports_on_the_failure_path") }

