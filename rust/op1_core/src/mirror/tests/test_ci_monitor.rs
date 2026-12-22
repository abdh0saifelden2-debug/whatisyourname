//! MIRROR of `tests/test_ci_monitor.py`.
//! The CI monitor script: its contract, and the two bugs that made it lie.
//! 
//! Why this file exists
//! --------------------
//! CI was previously "monitored" by starting a *local* full-suite run, polling it a few times, and
//! cancelling it at 37 minutes with **no result at all** — which both contradicted the standing rule
//! ("the full suite runs on CI, never locally") and produced no evidence. `scripts/ci_monitor.sh`
//! replaces that. These tests pin the properties that matter, each of which corresponds to something
//! that was actually wrong at some point:
//! 
//! 1. **The failure path must be reachable and honest.** Reading ``$?`` after ``fi`` printed
//!    ``RESULT: failure (exit 0)`` — that is the exit status of the ``if`` statement, not of
//!    ``gh``. A monitor that reports a contradictory status is worse than no monitor.
//! 2. **``--diagnose`` must target the latest FAILED run.** Resolving the latest run overall
//!    "diagnoses" a success and prints nothing useful.
//! 3. **Every documented exit code must exist in the script.** Callers branch on them.
//! 4. **The workflow it reads must still have the structure the script assumes** (one ``tests`` job,
//!    a fast and a slow pass). If that changes, the monitor's failure-diagnosis advice goes stale.
//! 
//! What is deliberately NOT tested here
//! ------------------------------------
//! No network. The script's live behaviour is verified by running it (``--list``, a known-failed run,
//! a known-success run), which needs ``gh`` auth and is therefore not a unit test. What *is* testable
//! offline is the script's logic contract and the workflow assumptions, and that is what follows.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _src()
pub fn r__src() -> pyo3::PyResult<()> { todo!("port tests/test_ci_monitor.py::_src") }

/// python: def test_the_script_exists_and_is_executable()
pub fn r_test_the_script_exists_and_is_executable() -> pyo3::PyResult<()> { todo!("port tests/test_ci_monitor.py::test_the_script_exists_and_is_executable") }

/// `bash -n` catches the quoting failures this script is prone to.
/// python: def test_the_script_parses_as_bash()
pub fn r_test_the_script_parses_as_bash() -> pyo3::PyResult<()> { todo!("port tests/test_ci_monitor.py::test_the_script_parses_as_bash") }

/// The header documents 0/1/8/9/10; each must appear as an actual `exit`.
/// python: def test_every_documented_exit_code_is_used(code)
pub fn r_test_every_documented_exit_code_is_used() -> pyo3::PyResult<()> { todo!("port tests/test_ci_monitor.py::test_every_documented_exit_code_is_used") }

/// The exact bug: `rc=$?` after `fi` reads the IF's status, not gh's.
/// python: def test_the_watch_status_is_captured_from_gh_itself()
pub fn r_test_the_watch_status_is_captured_from_gh_itself() -> pyo3::PyResult<()> { todo!("port tests/test_ci_monitor.py::test_the_watch_status_is_captured_from_gh_itself") }

/// A failing run must show WHY, not just that it failed.
/// python: def test_a_failure_prints_the_diagnosis()
pub fn r_test_a_failure_prints_the_diagnosis() -> pyo3::PyResult<()> { todo!("port tests/test_ci_monitor.py::test_a_failure_prints_the_diagnosis") }

/// An earlier version resolved the latest run overall, so it diagnosed a success.
/// python: def test_diagnose_uses_the_failed_run_resolver()
pub fn r_test_diagnose_uses_the_failed_run_resolver() -> pyo3::PyResult<()> { todo!("port tests/test_ci_monitor.py::test_diagnose_uses_the_failed_run_resolver") }

/// python: def test_the_failed_run_resolver_queries_failures()
pub fn r_test_the_failed_run_resolver_queries_failures() -> pyo3::PyResult<()> { todo!("port tests/test_ci_monitor.py::test_the_failed_run_resolver_queries_failures") }

/// python: def test_the_workflow_is_valid_yaml()
pub fn r_test_the_workflow_is_valid_yaml() -> pyo3::PyResult<()> { todo!("port tests/test_ci_monitor.py::test_the_workflow_is_valid_yaml") }

/// The monitor's failure advice assumes a fast and a slow pass exist.
/// python: def test_the_workflow_still_has_a_tests_job_with_two_passes()
pub fn r_test_the_workflow_still_has_a_tests_job_with_two_passes() -> pyo3::PyResult<()> { todo!("port tests/test_ci_monitor.py::test_the_workflow_still_has_a_tests_job_with_two_passes") }

/// A step with a `name` but no `run`/`uses` is a no-op that reads as coverage.
/// python: def test_every_test_step_actually_has_a_run_command()
pub fn r_test_every_test_step_actually_has_a_run_command() -> pyo3::PyResult<()> { todo!("port tests/test_ci_monitor.py::test_every_test_step_actually_has_a_run_command") }

/// The junit artifact is how a failure gets diagnosed without a rerun.
/// python: def test_the_workflow_uploads_results_even_on_failure()
pub fn r_test_the_workflow_uploads_results_even_on_failure() -> pyo3::PyResult<()> { todo!("port tests/test_ci_monitor.py::test_the_workflow_uploads_results_even_on_failure") }

/// Adopted from gh-dash (read at source): delegate the wait to gh, never hand-roll polling.
/// python: def test_the_pr_path_uses_ghs_own_watch()
pub fn r_test_the_pr_path_uses_ghs_own_watch() -> pyo3::PyResult<()> { todo!("port tests/test_ci_monitor.py::test_the_pr_path_uses_ghs_own_watch") }

/// gh pr checks on a branch with no PR gives a less clear error than saying so.
/// python: def test_a_missing_pr_is_reported_rather_than_crashing()
pub fn r_test_a_missing_pr_is_reported_rather_than_crashing() -> pyo3::PyResult<()> { todo!("port tests/test_ci_monitor.py::test_a_missing_pr_is_reported_rather_than_crashing") }

/// Rule 7: a ported structure cites the donor file and function.
/// python: def test_the_donor_is_credited_in_the_script()
pub fn r_test_the_donor_is_credited_in_the_script() -> pyo3::PyResult<()> { todo!("port tests/test_ci_monitor.py::test_the_donor_is_credited_in_the_script") }

/// The marker must be an ANSWER, not a blanket suppression.
/// python: def test_an_intentional_marker_silences_a_handler_but_a_bare_pass_does_not(tmp_path)
pub fn r_test_an_intentional_marker_silences_a_handler_but_a_bare_pass_does_not() -> pyo3::PyResult<()> { todo!("port tests/test_ci_monitor.py::test_an_intentional_marker_silences_a_handler_but_a_bare_pass_does_not") }

