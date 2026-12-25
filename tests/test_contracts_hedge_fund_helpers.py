"""R358: hundred-and-twenty-third contract -- `hedge_fund.helpers`: the OLS slope, the
safe division and the score clamp.

The three functions state their rules:

    compute_rolling_slope: "Compute the OLS slope of the last ``window`` values. Returns
    the slope coefficient (positive = trending up). None if insufficient data."

    safe_divide: "Safe division with NaN/zero/tiny protection."

    normalize_score: "Clamp a score to [floor, ceiling]." (with `if not
    np.isfinite(value): return (floor + ceiling) / 2`)

Measured and pinned:

* **slope**: a rising `[1..5]` series -> **+1.0**, a falling one -> **-1.0**, a flat
  series -> ~0, a NaN tail is dropped (`[1..5, NaN]` still +1.0), and **`None` for a
  series shorter than `max(3, window // 2)`** and for `None`;
* **safe_divide**: `10/2` -> 5.0; a **zero denominator -> `default`** (None, or the caller's
  value); a **1e-12 denominator -> default** (the epsilon guard); `None` numerator or
  denominator -> default; an **infinite numerator -> default**; and a caller `epsilon=5.0`
  rejects even `10/2`;
* **normalize_score**: `150 -> 100`, `-5 -> 0`, `50 -> 50`; and **a non-finite value
  (NaN or inf) returns the MIDPOINT** `(floor + ceiling) / 2` -- 50.0 on the default
  range, and **5.0** for `(0, 10)`.

**The discriminating case is `normalize_score`'s non-finite branch.** A body that simply
clamped with `max(floor, min(ceiling, value))` answers **100.0** for a NaN score (measured:
Python's `min(100.0, nan)` returns 100.0 because NaN comparisons are False) -- a
top-of-range score for a MISSING score -- where the function deliberately returns the
midpoint 50.0. The clause pins 50.0 / 5.0.

NOT pinned here: `extract_quarterly_series`, the readiness assessment and the config
accessors.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.hedge_fund.helpers import (
    compute_rolling_slope,
    normalize_score,
    safe_divide,
)

_UP = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
_FLAT = pd.Series([5.0] * 8)


def _ensures_slope(args, kwargs, result) -> bool:
    series = args[0]
    window = args[1] if len(args) > 1 else kwargs.get("window", 8)
    if series is None or len(series) < max(3, window // 2):
        return result is None
    recent = series.dropna().iloc[-window:]
    if len(recent) < 3:
        return result is None
    # THE RULE: the OLS slope of the last window, None if non-finite
    x = np.arange(len(recent), dtype=float)
    y = recent.values.astype(float)
    slope = float(np.polyfit(x, y, 1)[0])
    return result is not None and abs(result - slope) < 1e-9


def _ensures_divide(args, kwargs, result) -> bool:
    numerator, denominator = args[0], args[1]
    default = args[2] if len(args) > 2 else kwargs.get("default")
    epsilon = args[3] if len(args) > 3 else kwargs.get("epsilon", 1e-9)
    if numerator is None or denominator is None:
        return result == default
    n, d = float(numerator), float(denominator)
    # THE RULE: non-finite inputs and a tiny denominator fall back to the default
    if not math.isfinite(n) or not math.isfinite(d):
        return result == default
    if abs(d) < epsilon:
        return result == default
    expected = n / d
    if not math.isfinite(expected):
        return result == default
    return result is not None and abs(result - expected) < 1e-12


def _ensures_normalize(args, kwargs, result) -> bool:
    value = args[0]
    floor = args[1] if len(args) > 1 else kwargs.get("floor", 0.0)
    ceiling = args[2] if len(args) > 2 else kwargs.get("ceiling", 100.0)
    if not isinstance(result, float):
        return False
    # THE RULE: a non-finite score becomes the MIDPOINT, never NaN
    if not math.isfinite(value):
        return abs(result - (floor + ceiling) / 2.0) < 1e-12
    return abs(result - max(floor, min(ceiling, value))) < 1e-12


_SLOPE_CASES = (
    (_UP,),
    (-_UP,),
    (_FLAT,),
    (pd.Series([1.0, 2.0, 3.0, 4.0, 5.0, np.nan]),),
    (pd.Series([1.0, 2.0]),),
    (None,),
)
_DIVIDE_CASES = (
    (10, 2),
    (10, 0),
    (10, 1e-12),
    (None, 2),
    (10, None),
    (10, 0, -1.0),
    (float("inf"), 2),
    (10, 2, None, 5.0),
)
_NORMALIZE_CASES = (
    (150.0,),
    (-5.0,),
    (50.0,),
    (float("nan"),),
    (float("inf"),),
    (150.0, 0.0, 10.0),
    (float("nan"), 0.0, 10.0),
)

SLOPE_CONTRACT = Contract(
    name="compute_rolling_slope", requires=None, ensures=_ensures_slope, cases=_SLOPE_CASES
)
DIVIDE_CONTRACT = Contract(
    name="safe_divide", requires=None, ensures=_ensures_divide, cases=_DIVIDE_CASES
)
NORMALIZE_CONTRACT = Contract(
    name="normalize_score", requires=None, ensures=_ensures_normalize, cases=_NORMALIZE_CASES
)


def test_the_three_contracts_hold():
    assert SLOPE_CONTRACT.check(compute_rolling_slope) == len(_SLOPE_CASES)
    assert DIVIDE_CONTRACT.check(safe_divide) == len(_DIVIDE_CASES)
    assert NORMALIZE_CONTRACT.check(normalize_score) == len(_NORMALIZE_CASES)


def test_the_slope_is_the_ols_coefficient_and_none_when_short():
    assert abs(compute_rolling_slope(_UP) - 1.0) < 1e-9
    assert abs(compute_rolling_slope(-_UP) + 1.0) < 1e-9
    assert abs(compute_rolling_slope(_FLAT)) < 1e-9
    assert abs(compute_rolling_slope(pd.Series([1.0, 2.0, 3.0, 4.0, 5.0, np.nan])) - 1.0) < 1e-9
    assert compute_rolling_slope(pd.Series([1.0, 2.0])) is None
    assert compute_rolling_slope(None) is None


def test_safe_divide_guards_zero_tiny_none_and_infinite():
    assert safe_divide(10, 2) == 5.0
    assert safe_divide(10, 0) is None
    assert safe_divide(10, 1e-12) is None
    assert safe_divide(None, 2) is None
    assert safe_divide(10, None) is None
    assert safe_divide(10, 0, -1.0) == -1.0
    assert safe_divide(float("inf"), 2) is None
    assert safe_divide(10, 2, None, 5.0) is None


def test_normalize_score_clamps_and_uses_the_midpoint_for_non_finite():
    """The discriminating rule: NaN becomes the midpoint, never NaN."""
    assert normalize_score(150.0) == 100.0
    assert normalize_score(-5.0) == 0.0
    assert normalize_score(50.0) == 50.0
    assert normalize_score(float("nan")) == 50.0, "a NaN score was propagated"
    assert normalize_score(float("inf")) == 50.0
    assert normalize_score(150.0, 0.0, 10.0) == 10.0
    assert normalize_score(float("nan"), 0.0, 10.0) == 5.0


def test_the_contract_refuses_a_body_that_propagates_nan():
    def naive_clamp(value: float, floor: float = 0.0, ceiling: float = 100.0) -> float:
        """The pre-contract shortcut: `max(floor, min(ceiling, value))` only."""
        return max(floor, min(ceiling, value))

    try:
        NORMALIZE_CONTRACT.check(naive_clamp)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the NaN-propagating body.
        pass
    else:
        raise AssertionError("the clause accepted a body that propagates NaN")
    # measured: Python's `min(100.0, nan)` returns 100.0 (nan comparisons are False),
    # so the naive clamp answers 100.0 -- a top-of-range score for a MISSING score,
    # where the function deliberately answers the midpoint 50.0.
    assert naive_clamp(float("nan")) == 100.0
    assert not _ensures_normalize((float("nan"),), {}, naive_clamp(float("nan"))), (
        "the clause accepted 100.0 where the midpoint 50.0 is documented"
    )
