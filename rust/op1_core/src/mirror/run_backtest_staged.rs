//! MIRROR of `run_backtest_staged.py`.
//! Staged Backtest Compiler -- runs each sub-stage as a separate process.
//! 
//! Calls ``backtest_runner.py`` for each sub-stage, one after another, inside
//! a single long-lived supervisor process.  The supervisor never exits
//! between stages: the child process is replaced, the loop is not.  Output is
//! streamed live to the terminal and to a per-stage log.
//! 
//! If a sub-stage fails, the loop stops, saves the failure point, and prints
//! the exact ``--resume`` command.
//! 
//! Usage:
//!     python run_backtest_staged.py --market us_sec_edgar --company AAPL --end-date 2024-12-31
//!     python run_backtest_staged.py --resume --run-dir cache/backtest_AAPL_2024-12-31
//!     python run_backtest_staged.py --market us_sec_edgar --company AAPL --end-date 2024-12-31 --start-from 7.4.5
//!     python run_backtest_staged.py ... --detach   # detach the supervisor itself
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Read ``frequency_pipeline.mode`` without importing the pipeline.
/// python: def _frequency_mode()
pub fn r__frequency_mode() -> pyo3::PyResult<()> { todo!("port run_backtest_staged.py::_frequency_mode") }

/// python: def _color(text, code)
pub fn r__color() -> pyo3::PyResult<()> { todo!("port run_backtest_staged.py::_color") }

/// python: def _green(t)
pub fn r__green() -> pyo3::PyResult<()> { todo!("port run_backtest_staged.py::_green") }

/// python: def _yellow(t)
pub fn r__yellow() -> pyo3::PyResult<()> { todo!("port run_backtest_staged.py::_yellow") }

/// python: def _red(t)
pub fn r__red() -> pyo3::PyResult<()> { todo!("port run_backtest_staged.py::_red") }

/// python: def _cyan(t)
pub fn r__cyan() -> pyo3::PyResult<()> { todo!("port run_backtest_staged.py::_cyan") }

/// python: def _bold(t)
pub fn r__bold() -> pyo3::PyResult<()> { todo!("port run_backtest_staged.py::_bold") }

/// python: def _dim(t)
pub fn r__dim() -> pyo3::PyResult<()> { todo!("port run_backtest_staged.py::_dim") }

/// python: def _progress_bar(current, total, width)
pub fn r__progress_bar() -> pyo3::PyResult<()> { todo!("port run_backtest_staged.py::_progress_bar") }

/// Run a single stage via ``backtest_runner.py`` and stream its output.
/// python: def run_single_stage(stage_id, stage_name, run_dir, market, company, end_date, years)
pub fn r_run_single_stage() -> pyo3::PyResult<()> { todo!("port run_backtest_staged.py::run_single_stage") }

/// Index of the next stage to run, or ``None`` when nothing is known.
/// python: def find_resume_index(run_dir)
pub fn r_find_resume_index() -> pyo3::PyResult<()> { todo!("port run_backtest_staged.py::find_resume_index") }

/// Load accumulated progress from prior self-restart invocations.
/// python: def _load_progress(run_dir)
pub fn r__load_progress() -> pyo3::PyResult<()> { todo!("port run_backtest_staged.py::_load_progress") }

/// Persist progress to disk between self-restart invocations.
/// python: def _save_progress(run_dir, progress)
pub fn r__save_progress() -> pyo3::PyResult<()> { todo!("port run_backtest_staged.py::_save_progress") }

/// Print accumulated results from all prior invocations.
/// python: def _print_summary(run_dir)
pub fn r__print_summary() -> pyo3::PyResult<()> { todo!("port run_backtest_staged.py::_print_summary") }

/// python: def main()
pub fn r_main() -> pyo3::PyResult<()> { todo!("port run_backtest_staged.py::main") }

