"""R332: ninety-seventh contract -- the prediction-log horizon helpers, and the window
mismatch that made a stored actual return measure a shorter period than the record.

The module docstring states the purpose of `fill_actuals`: it "Fills in actual outcomes
for previous predictions", and the record's `actual_value` feeds `realized_ic` and the
ensemble weight adjustment in `prediction_aggregator.py:844`. The 1.5x calendar
convention is documented inside `fill_actuals`:

    target_date = rd + timedelta(days=int(h_days * 1.5))  # 1.5x for weekends

and `_lookup_actual` uses it (`target_ts = rd_ts + pd.Timedelta(days=int(h_days * 1.5))`).

**The defect this contract pins.** `_compute_actual_return` used the bare `h_days`
instead, and the line that computed the intended 1.5x value was a **no-op expression**
(`rd_ts + pd.Timedelta(days=int(h_days * 1.5))` with the result discarded). Measured on
a 100 -> 150 rising close series at `h=21`: this function returned **6.12%** while the
1.5x window gives **14.29%** -- and `fill_actuals` only admits a record once
`target_date` (the 1.5x date) has passed, so the stored `actual_value` for every
`return*` variable measured a **shorter window than the one the record was released
against**. Fixed to the 1.5x window; the two functions now agree exactly
(`_compute_actual_return(21) == _lookup_actual('close', 21)/start - 1`).

Pinned here: `_parse_horizon_days` maps `"Nd"` -> N and `"Nw"` -> 5N, is case- and
whitespace-insensitive, and returns **0 for anything else** (`"5x"`, `""`, `"D"`);
`_direction_of` is `up`/`down`/`flat` against a baseline with a **1e-6 tolerance**, falls
back to the **sign of the value** when there is no baseline or the baseline is 0, and
labels a zero value `flat`; `_baseline_value` is the last observed value at or before
`run_date` and `None` for a missing column, an all-NaN column or a cache of `None`; and
`_compute_actual_return` is `None` when close is missing/empty, when the start date is
past the data, or when `h_days` later is beyond it, and divides by the start value.

NOT pinned here: `store_predictions`/`_save_log` (the atomic write and the torn-line
tolerance were pinned by R66's test), and the ensemble-weight adjustment itself.
"""

from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd

from operator1.analysis.prediction_log import (
    _baseline_value,
    _compute_actual_return,
    _direction_of,
    _lookup_actual,
    _parse_horizon_days,
)
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.bdate_range("2024-01-01", periods=60)
_CLOSE = np.concatenate([np.full(10, 100.0), np.linspace(100.0, 150.0, 50)])
_CACHE = pd.DataFrame({"close": _CLOSE, "revenue": np.arange(1.0, 61.0)}, index=_INDEX)
_RUN = date(2024, 1, 2)


def _ensures_parse(args, _kwargs, result) -> bool:
    horizon = args[0]
    if not isinstance(result, int):
        return False
    h = horizon.lower().strip()
    if h.endswith("d"):
        try:
            return result == int(h[:-1])
        except ValueError:
            return result == 0
    if h.endswith("w"):
        try:
            return result == int(h[:-1]) * 5
        except ValueError:
            return result == 0
    return result == 0


def _ensures_direction(args, _kwargs, result) -> bool:
    value = args[0]
    baseline = args[1] if len(args) > 1 else None
    if result not in {"up", "down", "flat"}:
        return False
    if baseline is None or baseline == 0:
        # falls back to the sign of the value itself
        return result == ("up" if value > 0 else "down" if value < 0 else "flat")
    change = (value - baseline) / abs(baseline)
    if change > 1e-6:
        return result == "up"
    if change < -1e-6:
        return result == "down"
    return result == "flat"


def _ensures_return(args, _kwargs, result) -> bool:
    cache = args[0]
    h_days = args[2]
    if "close" not in cache.columns or cache["close"].dropna().empty:
        return result is None
    close = cache["close"].dropna()
    start_mask = close.index >= pd.Timestamp(args[1])
    if not start_mask.any():
        return result is None
    start_idx = close.index[start_mask][0]
    # THE RULE: the window is 1.5x the horizon in calendar days, the module's convention
    end_mask = close.index >= start_idx + pd.Timedelta(days=int(h_days * 1.5))
    if not end_mask.any():
        return result is None
    if close[start_idx] == 0:
        return result is None
    expected = float((close[close.index[end_mask][0]] - close[start_idx]) / close[start_idx])
    return result is not None and abs(result - expected) < 1e-12


_PARSE_CASES = tuple((s,) for s in ("1d", "5d", "1w", "2w", "5x", "", "D", "10D", " 3d "))
_DIRECTION_CASES = (
    (1.0, 0.5),
    (0.5, 1.0),
    (1.0, 1.0),
    (1.0000001, 1.0),
    (0.0, None),
    (5.0, None),
    (-5.0, None),
    (0.0, 0.0),
    (1.0, 0.0),
    (-1.0, 0.0),
)
_RETURN_CASES = (
    (_CACHE, _RUN, 5),
    (_CACHE, _RUN, 21),
    (pd.DataFrame({"x": [1.0]}), _RUN, 5),
    (pd.DataFrame({"close": []}, index=[]), _RUN, 5),
    (_CACHE.iloc[:12], _RUN, 21),
    (
        pd.DataFrame({"close": [0.0, 1.0, 2.0]}, index=pd.bdate_range("2024-01-01", periods=3)),
        _RUN,
        1,
    ),
)

PARSE_CONTRACT = Contract(
    name="_parse_horizon_days", requires=None, ensures=_ensures_parse, cases=_PARSE_CASES
)
DIRECTION_CONTRACT = Contract(
    name="_direction_of", requires=None, ensures=_ensures_direction, cases=_DIRECTION_CASES
)
RETURN_CONTRACT = Contract(
    name="_compute_actual_return", requires=None, ensures=_ensures_return, cases=_RETURN_CASES
)


def test_the_three_contracts_hold():
    assert PARSE_CONTRACT.check(_parse_horizon_days) == len(_PARSE_CASES)
    assert DIRECTION_CONTRACT.check(_direction_of) == len(_DIRECTION_CASES)
    assert RETURN_CONTRACT.check(_compute_actual_return) == len(_RETURN_CASES)


def test_the_horizon_parser_handles_days_weeks_and_the_zero_fallback():
    assert _parse_horizon_days("1d") == 1
    assert _parse_horizon_days("5d") == 5
    assert _parse_horizon_days("1w") == 5
    assert _parse_horizon_days("2w") == 10
    assert _parse_horizon_days("10D") == 10
    assert _parse_horizon_days(" 3d ") == 3
    assert _parse_horizon_days("5x") == 0
    assert _parse_horizon_days("") == 0
    assert _parse_horizon_days("D") == 0


def test_the_direction_uses_a_tolerance_and_a_sign_fallback():
    assert _direction_of(1.0, 0.5) == "up"
    assert _direction_of(0.5, 1.0) == "down"
    assert _direction_of(1.0, 1.0) == "flat"
    assert _direction_of(1.0000001, 1.0) == "flat", "the 1e-6 tolerance was not applied"
    assert _direction_of(5.0, None) == "up"
    assert _direction_of(-5.0, None) == "down"
    assert _direction_of(0.0, None) == "flat"
    assert _direction_of(1.0, 0.0) == "up"
    assert _direction_of(-1.0, 0.0) == "down"
    assert _direction_of(0.0, 0.0) == "flat"


def test_the_baseline_is_the_last_value_at_or_before_the_run_date():
    assert _baseline_value(_CACHE, "revenue", _RUN) == float(
        _CACHE["revenue"][_CACHE.index <= pd.Timestamp(_RUN)].iloc[-1]
    )
    assert _baseline_value(_CACHE, "not_a_column", _RUN) is None
    assert _baseline_value(None, "revenue", _RUN) is None
    assert _baseline_value(pd.DataFrame({"x": [float("nan")] * 3}), "x", _RUN) is None


def test_the_actual_return_uses_the_same_1_5x_window_as_the_lookup():
    """R332: `h_days` made the stored return measure a shorter window than the record."""
    got = _compute_actual_return(_CACHE, _RUN, 21)
    lookup = _lookup_actual(_CACHE, "close", _RUN, 21)
    assert got is not None and lookup is not None
    start = float(_CACHE["close"][_CACHE.index >= pd.Timestamp(_RUN)].iloc[0])
    assert abs(got - (lookup / start - 1.0)) < 1e-9, (got, lookup, start)
    assert abs(got - 0.14285714285714285) < 1e-9, got


def test_the_actual_return_is_none_on_missing_or_short_data():
    assert _compute_actual_return(pd.DataFrame({"x": [1.0]}), _RUN, 5) is None
    assert _compute_actual_return(pd.DataFrame({"close": []}, index=[]), _RUN, 5) is None
    assert _compute_actual_return(_CACHE.iloc[:12], _RUN, 21) is None


def test_the_contract_refuses_a_body_that_uses_the_bare_horizon():
    def bare_horizon(cache: pd.DataFrame, run_date: date, h_days: int) -> float | None:
        """The pre-R332 body: the end date is `start + h_days`, not `1.5 * h_days`."""
        if "close" not in cache.columns:
            return None
        close = cache["close"].dropna()
        if close.empty:
            return None
        mask = close.index >= pd.Timestamp(run_date)
        if not mask.any():
            return None
        start_idx = close.index[mask][0]
        end_mask = close.index >= start_idx + pd.Timedelta(days=h_days)
        if not end_mask.any():
            return None
        if close[start_idx] == 0:
            return None
        return float((close[close.index[end_mask][0]] - close[start_idx]) / close[start_idx])

    try:
        RETURN_CONTRACT.check(bare_horizon)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the bare-horizon body.
        pass
    else:
        raise AssertionError("the clause accepted the bare-horizon window")
    assert not _ensures_return((_CACHE, _RUN, 21), {}, bare_horizon(_CACHE, _RUN, 21)), (
        "the clause accepted a return measured over the bare horizon"
    )
    assert not math.isnan(_compute_actual_return(_CACHE, _RUN, 21))
