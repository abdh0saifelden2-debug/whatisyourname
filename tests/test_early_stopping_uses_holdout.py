"""Early stopping must key on a held-out split, not on the training loss.

Three loops in ``operator1/models/forecasting.py`` had the same defect, found by
reading Qlib's ``pytorch_lstm.py`` / ``pytorch_transformer.py`` for comparison:

| loop | what it did | why that is wrong |
|---|---|---|
| ``fit_lstm`` | early-stopped on the **training** loss | monotonically decreasing by construction, so patience could only fire when the optimiser stalled -- never on overfitting |
| ``fit_transformer`` | **no early stopping at all** | trained a fixed 40 epochs regardless of whether it was improving |
| ``fit_batched_lstm`` | early-stopped on the **training** loss | same as the first |

In all three the *only* thing early stopping exists to detect -- a model getting
worse on data it has not seen -- was undetectable. The irony is that each loop
already computed a holdout for reporting and then never consulted it.

``fit_lstm`` additionally kept the **last** epoch's weights rather than the best.

These tests pin the structural properties that make the defect impossible to
reintroduce silently. They are source-level where the property is structural,
because a full training run is slow and the property being tested is "does the
code consult the holdout at all", not a numeric outcome.
"""

from __future__ import annotations

import inspect

import pytest

from operator1.models import forecasting


def _source(fn_name: str) -> str:
    return inspect.getsource(getattr(forecasting, fn_name))


# ---------------------------------------------------------------------------
# The property that was missing: a validation signal drives the stop


@pytest.mark.parametrize("fn_name", ["fit_lstm", "fit_transformer", "fit_batched_lstm"])
def test_the_loop_consults_a_validation_split(fn_name):
    """Each loop must reference a val/holdout quantity in its stopping decision."""
    src = _source(fn_name)
    assert ("_val_loss" in src) or ("_have_val" in src), (
        f"{fn_name} does not consult a validation loss for its stopping decision"
    )


@pytest.mark.parametrize("fn_name", ["fit_lstm", "fit_transformer", "fit_batched_lstm"])
def test_the_stop_decision_is_not_the_training_loss(fn_name):
    """Guard the exact regression: `if loss.item() < best` must not come back.

    The training loss may still be *computed* (it is the backward target); what
    must not happen is using it as the comparison in the patience branch.
    """
    src = _source(fn_name)
    bad_patterns = [
        "if loss.item() < best_loss",
        "if loss_val < best_loss",
        "if loss.item() < best_loss * 0.999",
    ]
    for bad in bad_patterns:
        assert bad not in src, f"{fn_name} still stops on the training loss: {bad!r}"


@pytest.mark.parametrize("fn_name", ["fit_lstm", "fit_transformer"])
def test_best_weights_are_restored(fn_name):
    """Keeping the last epoch's weights is the second half of the bug."""
    src = _source(fn_name)
    assert "best_state" in src, f"{fn_name} does not track the best state"
    assert "load_state_dict(best_state)" in src, f"{fn_name} does not restore the best state"


def test_batched_lstm_validates_on_the_split_it_already_made():
    """The 15% tail must be used, not merely cut off and discarded."""
    src = _source("fit_batched_lstm")
    assert "X_val" in src and "Y_val" in src, (
        "fit_batched_lstm splits a validation tail but never uses it"
    )
    assert "_have_val" in src


# ---------------------------------------------------------------------------
# Behavioural: the holdout path is genuinely exercised


def test_lstm_still_fits_and_produces_finite_forecasts():
    """The fix must not break the happy path."""
    import numpy as np

    torch = pytest.importorskip("torch", reason="torch not installed")
    assert torch is not None

    rng = np.random.default_rng(0)
    series = np.cumsum(rng.normal(0, 0.01, 400)) + 100.0
    forecasts, metrics = forecasting.fit_lstm(
        series, n_forecast=3, lookback=20, epochs=8, random_state=42
    )
    assert forecasts is not None, f"LSTM fell back unexpectedly: {metrics.error}"
    assert len(forecasts) == 3
    assert np.isfinite(forecasts).all()


def test_lstm_records_metrics_after_the_fix():
    import numpy as np

    pytest.importorskip("torch", reason="torch not installed")
    rng = np.random.default_rng(1)
    series = np.cumsum(rng.normal(0, 0.01, 300)) + 50.0
    _, metrics = forecasting.fit_lstm(series, n_forecast=1, epochs=6, random_state=7)
    assert metrics.fitted is True or metrics.error is not None
    if metrics.fitted:
        assert metrics.n_train > 0


def test_early_stop_patience_is_used_as_written():
    """The constant must not be silently multiplied (it was `* 3` before)."""
    assert forecasting._EARLY_STOP_PATIENCE == 3
    src = _source("fit_lstm")
    assert "_EARLY_STOP_PATIENCE * 3" not in src, (
        "patience is still multiplied by 3, which lengthens the loop without documenting why"
    )
