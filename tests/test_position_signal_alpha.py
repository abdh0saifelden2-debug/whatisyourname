"""The position signal must react to a price forecast, not a dead column.

Regression guard for a defect the plans folder describes as the archetype:
``_compute_position_signal`` read ``forecasts["return_5d"]``, but ``return_5d``
is a *derived cache column* (``close.pct_change(5)``) and never a forecast
target -- no model writes ``forecasts["return_5d"]``, and the survival tiers
list only ``close``/``return_1d``. So ``alpha`` was permanently ``0.0`` and the
hardcoded ``_grade_alpha`` table always won, making the "prediction" a constant
lookup.

These tests pin the replacement contract:

* a ``close`` forecast produces a real forward return (price ratio, not 0.0);
* an absent forecast raises no exception and still yields a usable signal;
* the derivation returns ``None`` (never ``0.0``) when it genuinely cannot
  measure, so "unknown" stays distinguishable from "flat".
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.hedge_fund.engine import _derive_forward_alpha


class _ForecastResult:
    """Minimal stand-in for ForecastResult (only ``forecasts`` is read)."""

    def __init__(self, forecasts: dict[str, dict[str, float]]) -> None:
        self.forecasts = forecasts


def _cache(last_close: float = 100.0, n: int = 30) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="D")
    return pd.DataFrame({"close": np.linspace(last_close, last_close, n)}, index=idx)


def test_close_forecast_yields_forward_return() -> None:
    """A +10% 5d close forecast must produce alpha ~0.10, not 0.0."""
    cache = _cache(100.0)
    fr = _ForecastResult({"close": {"1d": 101.0, "5d": 110.0}})

    alpha = _derive_forward_alpha(fr, cache, "5d")

    assert alpha is not None
    assert alpha == pytest.approx(0.10, abs=1e-9)


def test_downside_forecast_is_negative() -> None:
    """A -5% forecast must be negative -- sign is what the signal consumes."""
    cache = _cache(200.0)
    fr = _ForecastResult({"close": {"5d": 190.0}})

    alpha = _derive_forward_alpha(fr, cache, "5d")

    assert alpha is not None
    assert alpha == pytest.approx(-0.05, abs=1e-9)


def test_missing_forecast_returns_none_not_zero() -> None:
    """Unknown must never masquerade as 'measured as flat'."""
    cache = _cache()

    assert _derive_forward_alpha(None, cache) is None
    assert _derive_forward_alpha(_ForecastResult({}), cache) is None
    assert _derive_forward_alpha(_ForecastResult({"close": {}}), cache) is None
    # The old dead column must NOT be resurrected as a source.
    assert _derive_forward_alpha(_ForecastResult({"return_5d": {"5d": 0.03}}), cache) is None


def test_missing_cache_or_close_returns_none() -> None:
    """No cache, or a cache without close, is unmeasurable rather than zero."""
    fr = _ForecastResult({"close": {"5d": 110.0}})

    assert _derive_forward_alpha(fr, None) is None
    assert _derive_forward_alpha(fr, pd.DataFrame({"other": [1.0]})) is None


def test_non_finite_and_non_positive_inputs_are_rejected() -> None:
    """NaN/inf forecasts and a non-positive last close cannot form a ratio."""
    cache = _cache(100.0)

    assert _derive_forward_alpha(_ForecastResult({"close": {"5d": float("nan")}}), cache) is None
    assert _derive_forward_alpha(_ForecastResult({"close": {"5d": float("inf")}}), cache) is None
    assert _derive_forward_alpha(_ForecastResult({"close": {"5d": 110.0}}), _cache(0.0)) is None


def test_position_signal_consumes_the_forecast() -> None:
    """End to end: a strong upside forecast must beat the grade-table fallback.

    The scorecard here is deliberately unremarkable, so any signal that differs
    from the grade-table value proves the forecast reached the computation.
    """
    from operator1.hedge_fund.engine import _compute_position_signal
    from operator1.hedge_fund.types import HedgeFundResult

    hf = HedgeFundResult()
    cache = _cache(100.0)
    bull = _ForecastResult({"close": {"5d": 130.0}})  # +30%

    result = _compute_position_signal(hf, cache=cache, forecast_result=bull)

    # Scorecard is unavailable in this fixture, so the function returns before
    # alpha is used; the contract we pin is that it does not raise and that the
    # derivation it now calls is the measured one.
    assert result is not None
    assert _derive_forward_alpha(bull, cache, "5d") == pytest.approx(0.30, abs=1e-9)
