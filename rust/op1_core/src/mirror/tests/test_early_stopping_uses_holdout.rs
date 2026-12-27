//! MIRROR of `tests/test_early_stopping_uses_holdout.py`.
//! Early stopping must key on a held-out split, not on the training loss.
//! 
//! Three loops in ``operator1/models/forecasting.py`` had the same defect, found by
//! reading Qlib's ``pytorch_lstm.py`` / ``pytorch_transformer.py`` for comparison:
//! 
//! | loop | what it did | why that is wrong |
//! |---|---|---|
//! | ``fit_lstm`` | early-stopped on the **training** loss | monotonically decreasing by construction, so patience could only fire when the optimiser stalled -- never on overfitting |
//! | ``fit_transformer`` | **no early stopping at all** | trained a fixed 40 epochs regardless of whether it was improving |
//! | ``fit_batched_lstm`` | early-stopped on the **training** loss | same as the first |
//! 
//! In all three the *only* thing early stopping exists to detect -- a model getting
//! worse on data it has not seen -- was undetectable. The irony is that each loop
//! already computed a holdout for reporting and then never consulted it.
//! 
//! ``fit_lstm`` additionally kept the **last** epoch's weights rather than the best.
//! 
//! These tests pin the structural properties that make the defect impossible to
//! reintroduce silently. They are source-level where the property is structural,
//! because a full training run is slow and the property being tested is "does the
//! code consult the holdout at all", not a numeric outcome.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _source(fn_name)
pub fn r__source() -> pyo3::PyResult<()> { todo!("port tests/test_early_stopping_uses_holdout.py::_source") }

/// Each loop must reference a val/holdout quantity in its stopping decision.
/// python: def test_the_loop_consults_a_validation_split(fn_name)
pub fn r_test_the_loop_consults_a_validation_split() -> pyo3::PyResult<()> { todo!("port tests/test_early_stopping_uses_holdout.py::test_the_loop_consults_a_validation_split") }

/// Guard the exact regression: `if loss.item() < best` must not come back.
/// python: def test_the_stop_decision_is_not_the_training_loss(fn_name)
pub fn r_test_the_stop_decision_is_not_the_training_loss() -> pyo3::PyResult<()> { todo!("port tests/test_early_stopping_uses_holdout.py::test_the_stop_decision_is_not_the_training_loss") }

/// Keeping the last epoch's weights is the second half of the bug.
/// python: def test_best_weights_are_restored(fn_name)
pub fn r_test_best_weights_are_restored() -> pyo3::PyResult<()> { todo!("port tests/test_early_stopping_uses_holdout.py::test_best_weights_are_restored") }

/// The 15% tail must be used, not merely cut off and discarded.
/// python: def test_batched_lstm_validates_on_the_split_it_already_made()
pub fn r_test_batched_lstm_validates_on_the_split_it_already_made() -> pyo3::PyResult<()> { todo!("port tests/test_early_stopping_uses_holdout.py::test_batched_lstm_validates_on_the_split_it_already_made") }

/// The fix must not break the happy path.
/// python: def test_lstm_still_fits_and_produces_finite_forecasts()
pub fn r_test_lstm_still_fits_and_produces_finite_forecasts() -> pyo3::PyResult<()> { todo!("port tests/test_early_stopping_uses_holdout.py::test_lstm_still_fits_and_produces_finite_forecasts") }

/// python: def test_lstm_records_metrics_after_the_fix()
pub fn r_test_lstm_records_metrics_after_the_fix() -> pyo3::PyResult<()> { todo!("port tests/test_early_stopping_uses_holdout.py::test_lstm_records_metrics_after_the_fix") }

/// The constant must not be silently multiplied (it was `* 3` before).
/// python: def test_early_stop_patience_is_used_as_written()
pub fn r_test_early_stop_patience_is_used_as_written() -> pyo3::PyResult<()> { todo!("port tests/test_early_stopping_uses_holdout.py::test_early_stop_patience_is_used_as_written") }

