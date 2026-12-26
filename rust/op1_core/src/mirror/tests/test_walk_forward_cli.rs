//! MIRROR of `tests/test_walk_forward_cli.py`.
//! The `--walk-forward` path must be reachable, safe by default, and guarded.
//! 
//! ``operator1/models/segment_plan.py`` existed with **zero consumers** -- the same
//! "declared but unread" defect the plans keep finding (``Segments.valid``, the
//! un-consumed ``n_real_obs``). These tests are what make it reachable *and* keep it
//! honest:
//! 
//! * **Off by default**: without ``--walk-forward`` the CLI behaves exactly as
//!   before, so nothing about existing runs changes.
//! * **Dry run by default**: planning never executes the pipeline, because a sweep
//!   costs N full runs. ``--run-plan`` is the only way to execute.
//! * **Guarded**: ``--run-plan`` refuses a sub-stage ``--stage``, since a
//!   window x sub-stage matrix multiplies the work for no benefit.
//! * **Leak-free**: every printed and written window satisfies
//!   ``train_end < test_start``.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _run(*args, timeout)
pub fn r__run() -> pyo3::PyResult<()> { todo!("port tests/test_walk_forward_cli.py::_run") }

/// python: def _plan(tmp_path, *args)
pub fn r__plan() -> pyo3::PyResult<()> { todo!("port tests/test_walk_forward_cli.py::_plan") }

/// The CLI must at least import; a broken import would fail every test here.
/// python: def cli_available()
pub fn r_cli_available() -> pyo3::PyResult<()> { todo!("port tests/test_walk_forward_cli.py::cli_available") }

/// python: def test_flags_are_documented(cli_available)
pub fn r_test_flags_are_documented() -> pyo3::PyResult<()> { todo!("port tests/test_walk_forward_cli.py::test_flags_are_documented") }

/// python: def test_expanding_plan_is_leak_free_and_anchored(cli_available, tmp_path)
pub fn r_test_expanding_plan_is_leak_free_and_anchored() -> pyo3::PyResult<()> { todo!("port tests/test_walk_forward_cli.py::test_expanding_plan_is_leak_free_and_anchored") }

/// python: def test_sliding_plan_holds_its_train_length(cli_available, tmp_path)
pub fn r_test_sliding_plan_holds_its_train_length() -> pyo3::PyResult<()> { todo!("port tests/test_walk_forward_cli.py::test_sliding_plan_holds_its_train_length") }

/// Without --run-plan the command only plans; nothing is run.
/// python: def test_dry_run_does_not_execute_the_pipeline(cli_available, tmp_path)
pub fn r_test_dry_run_does_not_execute_the_pipeline() -> pyo3::PyResult<()> { todo!("port tests/test_walk_forward_cli.py::test_dry_run_does_not_execute_the_pipeline") }

/// A window x sub-stage matrix is almost never what a user means.
/// python: def test_run_plan_refuses_a_sub_stage(cli_available, tmp_path)
pub fn r_test_run_plan_refuses_a_sub_stage() -> pyo3::PyResult<()> { todo!("port tests/test_walk_forward_cli.py::test_run_plan_refuses_a_sub_stage") }

/// python: def test_wf_valid_block_precedes_the_test_window(cli_available, tmp_path)
pub fn r_test_wf_valid_block_precedes_the_test_window() -> pyo3::PyResult<()> { todo!("port tests/test_walk_forward_cli.py::test_wf_valid_block_precedes_the_test_window") }

/// A strict parser must accept it -- the NaN-dialect defect, in this file.
/// python: def test_plan_is_written_as_real_json(cli_available, tmp_path)
pub fn r_test_plan_is_written_as_real_json() -> pyo3::PyResult<()> { todo!("port tests/test_walk_forward_cli.py::test_plan_is_written_as_real_json") }

/// Asking for more windows than history allows must not silently under-deliver.
/// python: def test_too_many_windows_fails_loudly(cli_available, tmp_path)
pub fn r_test_too_many_windows_fails_loudly() -> pyo3::PyResult<()> { todo!("port tests/test_walk_forward_cli.py::test_too_many_windows_fails_loudly") }

