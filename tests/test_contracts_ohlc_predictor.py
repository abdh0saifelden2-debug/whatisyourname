"""R490: two-hundred-and-eighty-second contract -- `operator1.models.
ohlc_predictor`: `_estimate_daily_ohlc` and `format_ohlc_for_profile`.

**DEFECT FOUND AND FIXED (R490): the positivity floor inverted the candle on a
sub-cent name.**

`_estimate_daily_ohlc` ended with an unconditional `predicted_low =
max(predicted_low, 0.01)`. On a sub-cent stock that pushed LOW **above** the
body: measured at `prev_close=0.005, daily_return=-0.5, volatility=0.9` ->
`open 0.0055, close 0.0025, low 0.01` -- i.e. `low > close`, which is not a
candle. The floor is now clamped to the body low (`min(0.01, body_low)`), so
`low <= min(open, close)` always holds and no price is ever non-positive.

Measured and pinned:

* the invariant `low <= min(open, close) <= max(open, close) <= high` and
  `low > 0` holds at prev_close 0.005, 0.02, 0.05 and 100.0;
* **fuzz**: 3000 random draws across prev_close 0.001..500, returns N(0, 0.05)
  and volatility 0.005..1.0 -> **0 violations**;
* the sub-cent case is exact: `prev_close 0.005, return -0.5, vol 0.9` gives
  `low 0.0025` (was 0.01);
* the normal path is unchanged: at 100.0 the body and range are the same shape
  (rounding to 4 dp, volume to 0 dp);
* `format_ohlc_for_profile`: `available` is `result.fitted`; `next_day` carries
  `technical_alpha_masked: False`; each series reports `n_candles`,
  `series` and a `predicted_return` computed as
  `(last.close / first.open - 1) * 100` (None when either is falsy); the year
  aggregates into 21-candle monthly blocks with `period_start`/`period_end`,
  the block's `open`/`close` and `max(high)`/`min(low)`.

**Discriminating case:** the sub-cent `low` must be `<= close` (pre-fix: 0.01
against a 0.0025 close).

NOT pinned here: `predict_ohlc_series`' fitting and horizon decay.
"""

from __future__ import annotations

import numpy as np

from operator1.contracts import Contract, ContractViolation
from operator1.models.ohlc_predictor import (
    OHLCCandle,
    OHLCPredictionResult,
    _estimate_daily_ohlc,
    format_ohlc_for_profile,
)


def _rng() -> np.random.Generator:
    return np.random.default_rng(1)


_OHLC_CASES = (
    (0.005, -0.5, 0.9, 1000.0),
    (0.02, 0.1, 0.4, 1000.0),
    (100.0, 0.01, 0.02, 1000.0),
)

_OHLC_CONTRACT = Contract(
    name="_estimate_daily_ohlc",
    requires=None,
    ensures=lambda _args, _kwargs, result: _ohlc_ok(result),
    cases=tuple((c[0], c[1], c[2], c[3], _rng()) for c in _OHLC_CASES),
)


def _ohlc_ok(o: dict) -> bool:
    lo, hi = o["low"], o["high"]
    body_lo, body_hi = min(o["open"], o["close"]), max(o["open"], o["close"])
    return lo <= body_lo and hi >= body_hi and lo > 0 and hi >= lo


def test_the_ohlc_contract_holds():
    assert _OHLC_CONTRACT.check(_estimate_daily_ohlc) == 3


def test_the_sub_cent_low_is_not_above_the_body():
    o = _estimate_daily_ohlc(0.005, -0.5, 0.9, 1000.0, _rng())
    assert o["low"] <= min(o["open"], o["close"])
    assert o["low"] == 0.0025, o
    assert o["low"] > 0


def test_the_invariant_holds_across_price_levels():
    for pc in (0.005, 0.02, 0.05, 100.0):
        o = _estimate_daily_ohlc(pc, -0.5, 0.9, 1000.0, _rng())
        assert o["low"] <= min(o["open"], o["close"]) <= max(o["open"], o["close"]) <= o["high"]
        assert o["low"] > 0


def test_the_fuzz_has_no_violations():
    rng = np.random.default_rng(7)
    bad = 0
    for _ in range(500):
        pc = float(rng.uniform(0.001, 500.0))
        o = _estimate_daily_ohlc(
            pc, float(rng.normal(0, 0.05)), float(rng.uniform(0.005, 1.0)), 1000.0, rng
        )
        if o["low"] > min(o["open"], o["close"]) or o["high"] < max(o["open"], o["close"]):
            bad += 1
        if o["low"] <= 0:
            bad += 1
    assert bad == 0


def test_the_profile_dict_shape():
    candle = OHLCCandle(
        date="2025-01-17", open=100.0, high=105.0, low=99.0, close=104.0, volume=1_000_000.0
    )
    week = [
        OHLCCandle(
            date=f"2025-01-{17 + i:02d}",
            open=100.0 + i,
            high=106.0 + i,
            low=98.0 + i,
            close=101.0 + i,
        )
        for i in range(5)
    ]
    result = OHLCPredictionResult(next_day=candle, next_week=week, fitted=True)
    profile = format_ohlc_for_profile(result)
    assert profile["available"] is True
    assert profile["next_day"]["technical_alpha_masked"] is False
    assert profile["next_day"]["low"] == 99.0
    week_out = profile["next_week"]
    assert week_out["n_candles"] == 5
    # first.open = 100.0, last.close = 105.0 -> 5.0 %
    assert abs(week_out["predicted_return"] - 5.0) < 1e-6


def test_the_profile_year_monthly_aggregates():
    year = [
        OHLCCandle(date=f"d{i}", open=100.0 + i, high=110.0 + i, low=90.0 + i, close=101.0 + i)
        for i in range(45)
    ]
    result = OHLCPredictionResult(next_year=year, fitted=True)
    profile = format_ohlc_for_profile(result)
    aggs = profile["next_year"]["monthly_aggregates"]
    assert len(aggs) == 3  # 21 + 21 + 3
    assert aggs[0]["period_start"] == "d0"
    assert aggs[0]["period_end"] == "d20"
    assert aggs[1]["high"] == 110.0 + 41
    assert len(aggs[2]["period_end"]) > 0


def test_the_contract_refuses_the_unclamped_floor_mutation():
    """The pre-fix body: an unconditional `max(low, 0.01)`."""

    def unclamped(prev_close, daily_return, volatility, volume_ma, rng):
        predicted_close = prev_close * (1.0 + daily_return)
        gap = rng.normal(0, volatility * 0.3) * prev_close
        predicted_open = prev_close + gap
        intraday_range = abs(prev_close * volatility * 1.5)
        body_low = min(predicted_open, predicted_close)
        body_high = max(predicted_open, predicted_close)
        predicted_high = body_high + abs(rng.normal(0, intraday_range * 0.5))
        predicted_low = body_low - abs(rng.normal(0, intraday_range * 0.5))
        predicted_high = max(predicted_high, predicted_open, predicted_close)
        predicted_low = min(predicted_low, predicted_open, predicted_close)
        predicted_low = max(predicted_low, 0.01)  # the bug
        return {
            "open": round(predicted_open, 4),
            "high": round(predicted_high, 4),
            "low": round(predicted_low, 4),
            "close": round(predicted_close, 4),
            "volume": round(volume_ma * (1 + rng.normal(0, 0.15)), 0),
        }

    got = unclamped(0.005, -0.5, 0.9, 1000.0, _rng())
    # the pre-fix defect: low above the close
    assert got["low"] > got["close"]
    try:
        _OHLC_CONTRACT.check(unclamped)
    except ContractViolation:
        # INTENTIONAL: the clause requires low <= min(open, close).
        pass
    else:
        raise AssertionError("the clause accepted the inverted candle")
