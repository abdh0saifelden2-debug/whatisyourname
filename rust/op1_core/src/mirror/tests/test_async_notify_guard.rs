//! MIRROR of `tests/test_async_notify_guard.py`.
//! Every `ui.notify` inside an async task must go through `_safe_notify` (R137).
//! 
//! ## The defect this pins
//! 
//! `_safe_notify` exists for one reason, stated in its own docstring: a task that runs for
//! minutes can outlive the page that started it. NiceGUI deletes the page's elements on
//! navigation, so the slot `ui.notify` resolves from no longer exists and the call raises
//! `RuntimeError` inside the background task — printing a traceback for a notification
//! nobody could see.
//! 
//! Measured before this guard: **6 direct `ui.notify` calls sat inside the two async test
//! runners** (`_run_all_tests`, `_run_layer_tests`) while the two async health runners
//! (`_run_health_check`, `_run_kaggle_health_check`) already used `_safe_notify`. So the
//! guard existed, was applied at two of four async entry points, and the other two had the
//! exact failure it was written for. A half-applied guard is the shape this engagement keeps
//! finding (R129's never-called `install_traceback_hook`, R120's never-called loader).
//! 
//! ## Why the check is AST-based rather than a grep
//! 
//! The property is about *where* the call sits — inside a coroutine or not — and a grep
//! cannot tell the difference between a `notify` in an async task and one in a synchronous
//! UI callback (which is safe: it runs inside the page's own context). The scan walks the
//! tree tracking the nearest enclosing function, so it reports exactly the calls that can
//! outlive a page.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _tree()
pub fn r__tree() -> pyo3::PyResult<()> { todo!("port tests/test_async_notify_guard.py::_tree") }

/// Line numbers of `target(...)` calls whose nearest enclosing function is a coroutine.
/// python: def _calls_in_async(tree, target)
pub fn r__calls_in_async() -> pyo3::PyResult<()> { todo!("port tests/test_async_notify_guard.py::_calls_in_async") }

/// The guard: an async background task must not call `ui.notify` unguarded.
/// python: def test_no_async_task_calls_ui_notify_directly()
pub fn r_test_no_async_task_calls_ui_notify_directly() -> pyo3::PyResult<()> { todo!("port tests/test_async_notify_guard.py::test_no_async_task_calls_ui_notify_directly") }

/// Proves the mechanism the guard relies on, by executing it.
/// python: def test_safe_notify_suppresses_the_closed_page_error()
pub fn r_test_safe_notify_suppresses_the_closed_page_error() -> pyo3::PyResult<()> { todo!("port tests/test_async_notify_guard.py::test_safe_notify_suppresses_the_closed_page_error") }

/// Falsifiability: the detector finds a known-bad case.
/// python: def test_the_scan_can_see_a_direct_notify_in_an_async_task()
pub fn r_test_the_scan_can_see_a_direct_notify_in_an_async_task() -> pyo3::PyResult<()> { todo!("port tests/test_async_notify_guard.py::test_the_scan_can_see_a_direct_notify_in_an_async_task") }

/// The discriminating half: a synchronous callback is safe and must not be flagged.
/// python: def test_the_scan_ignores_a_sync_callback()
pub fn r_test_the_scan_ignores_a_sync_callback() -> pyo3::PyResult<()> { todo!("port tests/test_async_notify_guard.py::test_the_scan_ignores_a_sync_callback") }

/// The two async health runners already used it — pinned so the pairing cannot drift.
/// python: def test_health_tasks_use_the_guarded_helper()
pub fn r_test_health_tasks_use_the_guarded_helper() -> pyo3::PyResult<()> { todo!("port tests/test_async_notify_guard.py::test_health_tasks_use_the_guarded_helper") }

/// Functions that call `ui.notify` directly (i.e. without `_safe_notify`'s suppress).
/// python: def _unguarded_notify_wrappers(tree)
pub fn r__unguarded_notify_wrappers() -> pyo3::PyResult<()> { todo!("port tests/test_async_notify_guard.py::_unguarded_notify_wrappers") }

/// R138: the hole a literal-only call check leaves.
/// python: def test_no_async_task_calls_an_unguarded_notify_wrapper()
pub fn r_test_no_async_task_calls_an_unguarded_notify_wrapper() -> pyo3::PyResult<()> { todo!("port tests/test_async_notify_guard.py::test_no_async_task_calls_an_unguarded_notify_wrapper") }

/// Falsifiability for the indirect check, both directions.
/// python: def test_the_wrapper_scan_finds_a_known_unguarded_wrapper()
pub fn r_test_the_wrapper_scan_finds_a_known_unguarded_wrapper() -> pyo3::PyResult<()> { todo!("port tests/test_async_notify_guard.py::test_the_wrapper_scan_finds_a_known_unguarded_wrapper") }

