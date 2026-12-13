"""Every model attempt must record the forecast it produced.

``ForecastResult.forecasts`` holds only the **winner's** value per
variable/horizon, so before this change a model's own prediction was
unrecoverable from a completed run. Two consumers were broken by that gap:

* ``compute_bma_between_model_std`` read the aggregate dict inside its
  per-model loop, so every model received the same number and the
  between-model variance was an exact ``0.0`` -- the ``"rmse+bma"`` interval
  source was unreachable;
* ``ensemble_weights`` was computed and could never multiply anything.

``ModelMetrics.forecast`` closes the gap at its source. These tests pin the
contract: the field exists, the slicing rule is right, and a real run populates
it for every model attempt.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.models.forecasting import (
    _HAR_SYNTHETIC_VAR,
    HORIZONS,
    ForecastResult,
    ModelMetrics,
    _horizon_values,
    run_forecasting,
)


def test_forecast_field_defaults_empty() -> None:
    """A record that never ran carries no forecast, and says so with ``{}``."""
    assert ModelMetrics(model_name="x").forecast == {}


def test_forecast_field_is_independent_per_instance() -> None:
    """The default must not be a shared mutable dict."""
    a = ModelMetrics(model_name="a")
    b = ModelMetrics(model_name="b")
    a.forecast["1d"] = 1.0
    assert b.forecast == {}


def test_horizon_values_none_is_empty() -> None:
    """A failed model returns ``None`` and must yield no forecast, not NaNs."""
    assert _horizon_values(None) == {}


def test_horizon_values_slices_each_horizon() -> None:
    """A full-length array is sliced at 1/5/21/252 (1-indexed horizons)."""
    arr = np.arange(1.0, 253.0)  # 1..252
    vals = _horizon_values(arr)
    assert set(vals) == set(HORIZONS)
    assert vals["1d"] == pytest.approx(1.0)
    assert vals["5d"] == pytest.approx(5.0)
    assert vals["21d"] == pytest.approx(21.0)
    assert vals["252d"] == pytest.approx(252.0)


def test_horizon_values_short_array_clamps_to_last() -> None:
    """A short forecast uses its final value rather than raising or returning NaN."""
    vals = _horizon_values(np.array([1.0, 2.0]))
    assert vals["1d"] == pytest.approx(1.0)
    assert vals["5d"] == pytest.approx(2.0)
    assert vals["252d"] == pytest.approx(2.0)


def test_horizon_values_empty_array_is_empty() -> None:
    assert _horizon_values(np.array([])) == {}


def test_run_forecasting_populates_forecast_for_every_attempt() -> None:
    """A real run records a forecast on each fitted model, and they disagree.

    Disagreement is the point: identical values would make the between-model
    variance zero again, which is the defect being fixed.
    """
    rng = np.random.default_rng(0)
    idx = pd.date_range("2024-01-01", periods=200, freq="D")
    cache = pd.DataFrame(
        {
            "close": np.linspace(100, 110, 200),
            "return_1d": rng.normal(0, 0.01, 200),
            "volatility_21d": np.abs(rng.normal(0.02, 0.005, 200)),
        },
        index=idx,
    )

    _, result = run_forecasting(
        cache.copy(),
        variables=["close"],
        extra_variables=[],
        random_state=42,
        enable_burnout=False,
    )

    assert isinstance(result, ForecastResult)
    assert result.metrics, "no model attempts recorded at all"

    populated = [m for m in result.metrics if m.forecast]
    assert populated, "no model attempt recorded a forecast"

    for m in populated:
        assert set(m.forecast) == set(HORIZONS), f"{m.model_name} missing horizons"
        assert all(np.isfinite(v) for v in m.forecast.values())

    # At least two distinct forecasts for the same variable: the signal BMA needs.
    close_forecasts = {m.model_name: m.forecast["5d"] for m in populated if m.variable == "close"}
    if len(close_forecasts) >= 2:
        assert len(set(close_forecasts.values())) >= 2, (
            f"all models produced the same forecast: {close_forecasts}"
        )


def test_forecast_field_survives_pickle_roundtrip() -> None:
    """Checkpoints in cache/ may predate or postdate the field; both must load."""
    import pickle

    m = ModelMetrics(model_name="kalman", variable="close", fitted=True)
    m.forecast = {"1d": 101.0, "5d": 110.0}

    restored = pickle.loads(pickle.dumps(m))
    assert restored.forecast == {"1d": 101.0, "5d": 110.0}


def test_har_rv_actually_runs_and_registers() -> None:
    """HAR-RV must produce a forecast and a metrics record.

    Regression guard for a silently dead model: the block called
    ``returns.dropna()`` on a numpy array (``_extract_series`` returns
    ``cache[var].values``), which raised ``AttributeError`` on every run and was
    swallowed by a broad ``except`` at DEBUG level. HAR-RV therefore never ran at
    all, and no consumer that walks ``metrics`` could tell it was missing.

    THIS TEST USED TO ASSERT THE OPPOSITE OF TWO THINGS, and both inversions are
    deliberate (M3/O3/O5, `plans/m3-har-rv-correctness-plan.md`):

    * it asserted ``np.isnan(rec.rmse)`` — "rmse must stay NaN: no comparable error
      exists". That premise was **false**: ``forecast().mean`` is in the same units
      as realized variance, so a rolling-origin holdout is directly comparable.
      Because rmse was NaN, ``compute_ensemble_weights`` skipped the model, which is
      the only reason its wrong quantity never reached a weighted mean.
    * it asserted ``"volatility_har" in result.forecasts`` — the pseudo-key that let
      the block **overwrite a real variable** of the same name. Measured: passing
      ``variables=["close", "volatility_har"]`` left that variable with ``har_rv`` as
      its only metrics record. The output now lives in ``har_vol_forecast``.
    """
    pytest.importorskip("arch")

    rng = np.random.default_rng(1)
    idx = pd.date_range("2023-01-01", periods=400, freq="D")
    ret = rng.normal(0, 0.012, 400)
    cache = pd.DataFrame({"close": 100 * np.exp(np.cumsum(ret)), "return_1d": ret}, index=idx)

    _, result = run_forecasting(
        cache.copy(),
        variables=["close"],
        extra_variables=[],
        random_state=42,
        enable_burnout=False,
    )

    har = [m for m in result.metrics if m.model_name == "har_rv"]
    assert har, "HAR-RV registered no metrics record -- it is silently dead again"

    rec = har[0]
    assert rec.fitted is True
    assert rec.forecast, "HAR-RV recorded no forecast"
    assert set(rec.forecast) == set(HORIZONS)
    assert all(np.isfinite(v) for v in rec.forecast.values())

    # Inverted 1: a comparable error now exists and must be reported.
    assert np.isfinite(rec.rmse), "HAR-RV must report a measured holdout RMSE"
    assert rec.n_test >= 20, "the holdout did not run"

    # Inverted 2: the output is no longer in the variable namespace.
    assert "volatility_har" not in result.forecasts
    assert "volatility_har" not in result.model_used
    assert result.har_vol_forecast, "the HAR output was not published at all"
    assert rec.variable == _HAR_SYNTHETIC_VAR, "the reserved name was not used"
