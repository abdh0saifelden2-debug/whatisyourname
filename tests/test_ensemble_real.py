"""The ensemble must actually be an ensemble.

Two findings from `RESEARCH_STATE.md`, both verified by execution before the fix:

**F02** — `compute_bma_between_model_std` read `forecasts.get(variable)` *inside*
its per-model loop. That dict holds only the cascade winner's value, so every model
was assigned the identical number, `sum(w*(fc-mu)^2)` was exactly `0`, and the
function returned `0.0` for every input. Measured: two fitted models with RMSE 1.0
and 3.0 returned `0.0` for a forecast of `110.0` **and** for `999.0` — the result
did not depend on the forecast at all. The `"rmse+bma"` interval source was
therefore unreachable.

**F03** — `ensemble_weights` was computed, then blended through IC calibration,
prediction-log feedback, survival-mode blending and regime blending, and never
multiplied a forecast. `aggregate_forecasts` copied the winner's values; the one
per-variable weight use was an `ensemble_weight=` display field.

These tests pin the corrected behaviour, and the negative controls are the point:
each one states what a *wrong* implementation would have returned.
"""

from __future__ import annotations

import math
from typing import ClassVar

import pytest

from operator1.models.forecasting import ForecastResult, ModelMetrics
from operator1.models.prediction_aggregator import (
    aggregate_forecasts,
    compute_bma_between_model_std,
)


def _m(name: str, var: str, rmse: float, forecast: dict[str, float]) -> ModelMetrics:
    return ModelMetrics(
        model_name=name, variable=var, rmse=rmse, mae=rmse * 0.8, fitted=True, forecast=forecast
    )


# ---------------------------------------------------------------------------
# F02 — BMA between-model variance
# ---------------------------------------------------------------------------


def test_disagreeing_models_produce_nonzero_bma() -> None:
    """The exact case that returned 0.0 before the fix.

    RMSE 10 and 30 (a 20-underlying-scale dispersion) so the median-RMSE cap does
    not bind and the raw between-model variance is observable:
      weights {kalman: 0.75, tree: 0.25} (inverse RMSE)
      mean = 0.75*100 + 0.25*130 = 107.5
      var  = 0.75*56.25 + 0.25*506.25 = 168.75  ->  std ~12.99
    """
    m1 = _m("kalman", "close", 10.0, {"5d": 100.0})
    m2 = _m("tree", "close", 30.0, {"5d": 130.0})

    result = compute_bma_between_model_std([m1, m2], {"close": {"5d": 110.0}}, "close", "5d")

    assert result > 0.0, "models disagree by 30 but the between-model std is zero"
    assert result == pytest.approx(12.99, abs=0.05)


def test_bma_respects_the_median_rmse_cap() -> None:
    """The cap at 3x the median RMSE bounds the term, and it does bind here.

    With RMSE 1.0 and 3.0 the raw variance is 168.75 but the cap is
    (3 * 2.0)^2 = 36, so the result is sqrt(36) = 6.0. Recorded as its own test
    because an earlier version of the test above asserted 12.99 for this input
    and failed -- the assertion was wrong, not the code.
    """
    m1 = _m("kalman", "close", 1.0, {"5d": 100.0})
    m2 = _m("tree", "close", 3.0, {"5d": 130.0})

    result = compute_bma_between_model_std([m1, m2], {"close": {"5d": 110.0}}, "close", "5d")

    assert result == pytest.approx(6.0), "the median-RMSE cap is no longer binding as expected"
    # The uncapped value would have been ~12.99; the cap must be the smaller of the two.
    assert result < 12.99


def test_bma_no_longer_reads_the_aggregate_dict() -> None:
    """The fix's signature: changing the aggregate forecast cannot move the result.

    Before the fix this function's output was *entirely* determined by the
    aggregate value (all models received it, so the variance was always 0). Now
    the parameter is unread, so two different aggregate values must agree exactly.
    """
    m1 = _m("kalman", "close", 1.0, {"5d": 100.0})
    m2 = _m("tree", "close", 3.0, {"5d": 130.0})

    a = compute_bma_between_model_std([m1, m2], {"close": {"5d": 110.0}}, "close", "5d")
    b = compute_bma_between_model_std([m1, m2], {"close": {"5d": 999.0}}, "close", "5d")

    assert a == b, "the aggregate dict is still influencing the result"
    assert a > 0.0


def test_bma_is_zero_for_a_single_model() -> None:
    """One model has no between-model variance to speak of."""
    m1 = _m("kalman", "close", 1.0, {"5d": 100.0})
    assert compute_bma_between_model_std([m1], {"close": {"5d": 110.0}}, "close", "5d") == 0.0


def test_bma_is_zero_when_models_agree_exactly() -> None:
    m1 = _m("kalman", "close", 1.0, {"5d": 100.0})
    m2 = _m("tree", "close", 3.0, {"5d": 100.0})
    assert compute_bma_between_model_std([m1, m2], {"close": {"5d": 110.0}}, "close", "5d") == 0.0


def test_bma_ignores_models_with_unmeasured_error() -> None:
    """A model whose error was never measured must not vote.

    This is load-bearing, not cosmetic: `global_lightgbm` reports `rmse=nan`
    while emitting forecasts wrong by three to six orders of magnitude on
    small-magnitude targets (measured: close 5d at -198413 vs actual 83.88).
    """
    good1 = _m("kalman", "close", 1.0, {"5d": 100.0})
    good2 = _m("tree", "close", 3.0, {"5d": 130.0})
    outlier = _m("lgbm", "close", float("nan"), {"5d": 1e6})

    without = compute_bma_between_model_std([good1, good2], {"close": {"5d": 110.0}}, "close", "5d")
    with_outlier = compute_bma_between_model_std(
        [good1, good2, outlier], {"close": {"5d": 110.0}}, "close", "5d"
    )

    assert with_outlier == without, "a nan-RMSE model's 1e6 forecast entered the variance"


def test_bma_ignores_other_variables_metrics() -> None:
    """A metric for a different variable must not contribute."""
    m_close = _m("kalman", "close", 1.0, {"5d": 100.0})
    m_rev = _m("tree", "revenue", 3.0, {"5d": 1e9})

    assert (
        compute_bma_between_model_std([m_close, m_rev], {"close": {"5d": 110.0}}, "close", "5d")
        == 0.0
    )


def test_bma_missing_forecast_field_is_safe() -> None:
    """A record with no recorded forecast behaves as one model, not a crash."""
    m1 = _m("kalman", "close", 1.0, {"5d": 100.0})
    m2 = ModelMetrics(model_name="tree", variable="close", rmse=3.0, fitted=True)  # forecast={}
    assert compute_bma_between_model_std([m1, m2], {"close": {"5d": 110.0}}, "close", "5d") == 0.0


# ---------------------------------------------------------------------------
# F03 — the weights must reach the point forecast
# ---------------------------------------------------------------------------


def _two_model_result() -> ForecastResult:
    fr = ForecastResult()
    fr.forecasts = {"close": {"1d": 110.0, "5d": 110.0}}
    fr.metrics = [
        _m("kalman", "close", 1.0, {"1d": 100.0, "5d": 100.0}),
        _m("tree", "close", 3.0, {"1d": 130.0, "5d": 130.0}),
    ]
    fr.model_used = {"close": "tree"}
    return fr


def test_weights_none_reproduces_the_old_behaviour() -> None:
    """Opt-out must be exactly the winner's value -- the non-destruction guarantee."""
    agg = aggregate_forecasts(_two_model_result())
    assert agg["close"]["5d"] == 110.0
    assert agg["close"]["1d"] == 110.0


def test_weights_apply_a_weighted_mean() -> None:
    """0.75*100 + 0.25*130 = 107.5, versus the winner's 110.0."""
    agg = aggregate_forecasts(_two_model_result(), ensemble_weights={"kalman": 0.75, "tree": 0.25})
    assert agg["close"]["5d"] == pytest.approx(107.5)
    assert agg["close"]["1d"] == pytest.approx(107.5)


def test_weights_are_normalised_over_models_present() -> None:
    """A weight for a model with no forecast for this variable cannot drag the mean.

    Before normalising, a stray weight would pull the result toward zero.
    """
    agg = aggregate_forecasts(
        _two_model_result(),
        ensemble_weights={"kalman": 0.75, "tree": 0.25, "absent_model": 5.0},
    )
    assert agg["close"]["5d"] == pytest.approx(107.5)


def test_single_model_is_not_averaged() -> None:
    """With only one model there is nothing to average; the winner stands."""
    fr = ForecastResult()
    fr.forecasts = {"close": {"5d": 110.0}}
    fr.metrics = [_m("kalman", "close", 1.0, {"5d": 100.0})]
    fr.model_used = {"close": "kalman"}
    agg = aggregate_forecasts(fr, ensemble_weights={"kalman": 1.0})
    assert agg["close"]["5d"] == 110.0


def test_nan_rmse_model_excluded_from_the_weighted_mean() -> None:
    """Same rule as BMA: an unmeasured error does not vote."""
    fr = _two_model_result()
    fr.metrics.append(_m("lgbm", "close", float("nan"), {"5d": 1e6}))

    agg = aggregate_forecasts(fr, ensemble_weights={"kalman": 0.75, "tree": 0.25, "lgbm": 0.9})

    assert agg["close"]["5d"] == pytest.approx(107.5), "the 1e6 outlier entered the mean"


def test_forward_pass_blend_still_applies_after_weighting() -> None:
    """The 1d online-state blend keeps its meaning: applied to whatever produced the point."""

    class _Wrapper:
        def predict(self, _x):
            return [90.0]

    class _FP:
        model_states: ClassVar[dict] = {"close": _Wrapper()}

    agg = aggregate_forecasts(
        _two_model_result(),
        forward_pass_result=_FP(),
        ensemble_weights={"kalman": 0.75, "tree": 0.25},
    )
    # 0.7 * 107.5 + 0.3 * 90.0
    assert agg["close"]["1d"] == pytest.approx(0.7 * 107.5 + 0.3 * 90.0)
    # 5d is untouched by the forward-pass blend
    assert agg["close"]["5d"] == pytest.approx(107.5)


def test_fully_agreeing_models_are_unaffected_by_weights() -> None:
    """If every model says the same thing, weighting cannot change it."""
    fr = ForecastResult()
    fr.forecasts = {"close": {"5d": 110.0}}
    fr.metrics = [
        _m("kalman", "close", 1.0, {"5d": 100.0}),
        _m("tree", "close", 3.0, {"5d": 100.0}),
    ]
    agg = aggregate_forecasts(fr, ensemble_weights={"kalman": 1.0, "tree": 99.0})
    assert agg["close"]["5d"] == pytest.approx(100.0)


def test_no_metric_records_leaves_forecasts_untouched() -> None:
    """Weights requested but nothing to weight: the winner's value survives."""
    fr = ForecastResult()
    fr.forecasts = {"close": {"5d": 110.0}}
    fr.metrics = []
    agg = aggregate_forecasts(fr, ensemble_weights={"kalman": 1.0})
    assert agg["close"]["5d"] == 110.0


def test_math_nan_check_is_not_defeated_by_mae() -> None:
    """Guard the specific expression: `rmse is None or isnan(rmse)` excludes only nan/None.

    A finite rmse with nan mae must still be included, or the filter is too broad.
    """
    m = ModelMetrics(
        model_name="kalman",
        variable="close",
        rmse=1.0,
        mae=float("nan"),
        fitted=True,
        forecast={"5d": 100.0},
    )
    other = _m("tree", "close", 3.0, {"5d": 130.0})
    assert not math.isnan(m.rmse)
    assert compute_bma_between_model_std([m, other], {"close": {"5d": 110.0}}, "close", "5d") > 0.0
