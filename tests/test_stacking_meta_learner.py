"""R95: the F1 stacking meta-learner read a key that nothing writes.

`forecasting.py` appends `"per_model": per_model_preds` to `predictions_log`, and the
other consumers in that module read `per_model`. `train_stacking_meta_learner` read
`entry.get("predictions")` -- a key no producer emits -- so `model_names` was always
empty, `len(model_names) < 2` returned `None`, and the function had never produced a
weight. These tests fail against the pre-fix read.
"""

from __future__ import annotations

from operator1.models.prediction_aggregator import train_stacking_meta_learner


def _log(n: int = 60) -> list[dict]:
    """A predictions_log in the shape `forecasting.py:6235` actually writes."""
    return [
        {
            "day": i,
            "variable": "close",
            "predicted": float(i * 2 + 0.75),
            "actual": float(i * 2 + 1.0),
            "per_model": {"a": float(i * 2), "b": float(i * 2 + 1.5)},
        }
        for i in range(n)
    ]


def test_stacking_learner_reads_the_key_the_predictions_log_writes() -> None:
    """Pre-fix this returned None because it read `predictions` instead of `per_model`."""
    weights = train_stacking_meta_learner(_log())
    assert weights is not None, (
        "returned None for a valid predictions_log: it is reading `predictions` while the "
        "producer writes `per_model` (forecasting.py:6244)"
    )
    assert set(weights) == {"a", "b"}
    assert abs(sum(weights.values()) - 1.0) < 1e-9, "weights must be normalised to 1"


def test_the_legacy_predictions_key_still_works() -> None:
    """Backward compatibility for a caller that still passes the older shape."""
    legacy = [
        {"actual": float(i * 2 + 1), "predictions": {"a": float(i * 2), "b": float(i * 2 + 1.5)}}
        for i in range(60)
    ]
    assert train_stacking_meta_learner(legacy) is not None


def test_too_few_samples_still_returns_none() -> None:
    """The 50-sample floor must remain -- that is a real guard, not a bug."""
    assert train_stacking_meta_learner(_log(20)) is None
