//! MIRROR of `tests/test_entry_point_parity.py`.
//! The two entry points must not diverge silently.
//! 
//! ``main.py`` and ``backtest_runner.py`` both apply the same 17 feature steps.
//! Nothing declared that sequence, nothing compared the two, and the repo has paid
//! for this shape **13 times**: ``fix-guide-extract-stage-1-into-shared-sub-stages-
//! eliminate-parity-bugs.md`` records 13 separate parity-fix commits for
//! ``backtest_runner.py``, every one of them "one path was edited, the other was
//! not".
//! 
//! Measured today, the divergence **already exists**: the two files apply
//! ``compute_peer_ranking`` and ``compute_news_sentiment`` in the opposite order.
//! 
//! * ``main.py``           — line 2385 then 2413
//! * ``backtest_runner.py`` — line 1359 then 1417
//! 
//! It is harmless *as of this commit* because the two steps are independent
//! (``news_sentiment`` reads nothing ``peer_ranking`` writes and vice versa —
//! verified by column analysis in ``plans/qlib-structure-round3-plan.md`` PART 9).
//! That is a coincidence, not a guarantee. These tests turn it into an invariant:
//! the order may differ only where it is **declared** to, and any new divergence
//! fails here instead of in a backtest six months from now.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Line number of the first call to *call_name*, or None when absent.
/// python: def _first_line_of(call_name, path)
pub fn r__first_line_of() -> pyo3::PyResult<()> { todo!("port tests/test_entry_point_parity.py::_first_line_of") }

/// Registered steps in the order *path* first calls them.
/// python: def _pipeline_order(path)
pub fn r__pipeline_order() -> pyo3::PyResult<()> { todo!("port tests/test_entry_point_parity.py::_pipeline_order") }

/// python: def orders()
pub fn r_orders() -> pyo3::PyResult<()> { todo!("port tests/test_entry_point_parity.py::orders") }

/// A step present in one path and absent from the other is the classic parity bug.
/// python: def test_both_entry_points_apply_the_same_steps(orders)
pub fn r_test_both_entry_points_apply_the_same_steps() -> pyo3::PyResult<()> { todo!("port tests/test_entry_point_parity.py::test_both_entry_points_apply_the_same_steps") }

/// Any pairwise inversion must appear in ``_DECLARED_ORDER_EXEMPTIONS``.
/// python: def test_order_divergence_is_declared(orders)
pub fn r_test_order_divergence_is_declared() -> pyo3::PyResult<()> { todo!("port tests/test_entry_point_parity.py::test_order_divergence_is_declared") }

/// An exemption that no longer describes reality must be removed.
/// python: def test_declared_exemptions_still_hold(orders)
pub fn r_test_declared_exemptions_still_hold() -> pyo3::PyResult<()> { todo!("port tests/test_entry_point_parity.py::test_declared_exemptions_still_hold") }

/// The declared order must be the order main.py actually uses.
/// python: def test_main_pipeline_order_matches_main_py(orders)
pub fn r_test_main_pipeline_order_matches_main_py() -> pyo3::PyResult<()> { todo!("port tests/test_entry_point_parity.py::test_main_pipeline_order_matches_main_py") }

