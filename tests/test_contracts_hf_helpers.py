"""R397: hundred-and-seventy-seventh to hundred-and-seventy-ninth contracts -- the three
numeric helpers in `hedge_fund/helpers.py` that every HF scorer divides, slopes and clamps
through: `compute_rolling_slope`, `safe_divide` and `normalize_score`.

**177 -- `compute_rolling_slope`.** Docstring: "Compute the OLS slope of the last `window`
values. Returns the slope coefficient (positive = trending up). None if insufficient
data." The body states the guard as `len(series) < max(3, window // 2)` -> None, then
`dropna().iloc[-window:]` with a second `len(recent) < 3` -> None.

Measured and pinned: a clean ramp of slope 1.0 returns **1.0** (to float precision),
a flat series returns **exactly 0.0** (R483; np.polyfit alone gave float noise of either sign, 1.5e-16), **fewer than three usable points returns `None`**
(1, 2 or 3 points with the default `window=8` all give None, 4 points give 1.0 --
the guard is `max(3, window // 2)` = 4 there), `None` input gives None, an all-NaN
series gives None, and **NaN values are dropped before the fit** -- `[1, nan, 3, 4, 5]`
fits the four surviving points and returns **1.3**, not a NaN-poisoned slope.

**The discriminating case is the `dropna` before the slice/fit.** A body fitting the raw
values returns a finite slope for a series with holes (numpy would silently propagate the
NaN into a NaN slope, or, if it filled, a different line); the clause pins 1.3, which only
the dropped version produces.

**The second discriminating case is the None guard.** A body that fell through to
`np.polyfit` on two points returns a number rather than None -- a slope from two data
points is exactly the noise the guard is there to refuse.

**178 -- `safe_divide`.** Docstring: "Safe division with NaN/zero/tiny protection." The
body returns `default` when either side is None, when either is non-finite, when the
denominator is under `epsilon`, or when the result is non-finite; otherwise it returns the
quotient.

Measured and pinned: `10/2 -> 5.0`; **a zero denominator returns the default** (None by
default, `-1` when given); `1 / 1e-12` returns the default because the denominator is
under the 1e-9 epsilon; `None` on either side returns the default; a NaN numerator or an
infinite denominator returns the default; and a **non-numeric string returns the default**
instead of raising.

**The discriminating case is the epsilon.** A body testing `denominator == 0` divides by
1e-12 and returns a **1e12** quotient -- a plausible float that then propagates into
every ratio (a margin, a coverage, a spread). The clause pins the measurement.

**179 -- `normalize_score`.** Docstring: "Clamp a score to [floor, ceiling]." Measured:
**150 clamps to 100, -20 clamps to 0, and a non-finite input returns the MIDPOINT
`(floor + ceiling) / 2` = 50** (the "unmeasurable reads as neutral" rule the HF scorecards
rely on, not 0.0 and not NaN), and an in-range value passes through unchanged.

**The discriminating case is the non-finite midpoint.** A body returning 0.0 (or NaN) for
NaN scores a missing component as the *best* or *broken* case; the midpoint is the
documented neutral, and the clause pins it.

NOT pinned here: `extract_quarterly_series`, `extract_latest_value`,
`extract_qoq_changes`, `assess_hf_readiness` and `get_hf_weight`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.hedge_fund.helpers import (
    compute_rolling_slope,
    normalize_score,
    safe_divide,
)

# ---------------------------------------------------------------- 177


def _ensures_slope(args, _kwargs, result) -> bool:
    series = args[0]
    window = args[1] if len(args) > 1 else 8
    if result is not None and not isinstance(result, float):
        return False
    # THE RULE: None input or a run shorter than max(3, window // 2) is None
    if series is None or len(series) < max(3, window // 2):
        return result is None
    recent = series.dropna().iloc[-window:]
    # THE RULE: fewer than three surviving points after dropna is None
    if len(recent) < 3:
        return result is None
    x = np.arange(len(recent), dtype=float)
    y = recent.values.astype(float)
    # R483: a constant series has slope 0 by definition (np.polyfit gives float
    # noise of either sign, which flipped fcf_quality.degradation_flag to True).
    if y.size and np.ptp(y) == 0.0:
        return result == 0.0
    slope = float(np.polyfit(x, y, 1)[0])
    return result == slope


_SLOPE_CASES = (
    (pd.Series([1.0, 2.0, 3.0, 4.0, 5.0]),),
    (pd.Series([5.0] * 10),),
    (pd.Series([1.0]),),
    (pd.Series([1.0, 2.0, 3.0]),),
    (pd.Series([1.0, np.nan, 3.0, 4.0, 5.0]),),
    (pd.Series([np.nan] * 10),),
    (None,),
    (pd.Series([0.0, 0.0, 0.0, 1.0, 2.0, 3.0]), 3),
    (pd.Series([2.0, 4.0, 6.0, 8.0]),),
)

SLOPE_CONTRACT = Contract(
    name="compute_rolling_slope", requires=None, ensures=_ensures_slope, cases=_SLOPE_CASES
)


# ---------------------------------------------------------------- 178


def _ensures_safe_divide(args, _kwargs, result) -> bool:
    numerator = args[0]
    denominator = args[1]
    default = args[2] if len(args) > 2 else None
    epsilon = args[3] if len(args) > 3 else 1e-9
    if result is not None and not isinstance(result, float):
        return False
    # THE RULE: None on either side is the default
    if numerator is None or denominator is None:
        return result == default
    try:
        n, d = float(numerator), float(denominator)
    except (TypeError, ValueError):
        # THE RULE: a non-numeric operand is the default, not an exception
        return result == default
    # THE RULE: non-finite inputs, a denominator under epsilon, or a non-finite quotient
    if not np.isfinite(n) or not np.isfinite(d):
        return result == default
    if abs(d) < epsilon:
        return result == default
    quotient = n / d
    return result == (quotient if np.isfinite(quotient) else default)


_DIVIDE_CASES = (
    (10.0, 2.0),
    (10.0, 0.0),
    (10.0, 0.0, -1.0),
    (None, 2.0),
    (1.0, None, 0.0),
    (float("nan"), 1.0),
    (1.0, float("inf")),
    (1.0, 1e-12),
    ("x", 1.0, 9.0),
    (-9.0, 3.0),
)

SAFE_DIVIDE_CONTRACT = Contract(
    name="safe_divide", requires=None, ensures=_ensures_safe_divide, cases=_DIVIDE_CASES
)


# ---------------------------------------------------------------- 179


def _ensures_normalize(args, _kwargs, result) -> bool:
    value = args[0]
    floor = args[1] if len(args) > 1 else 0.0
    ceiling = args[2] if len(args) > 2 else 100.0
    if not isinstance(result, (int, float)):
        return False
    # THE RULE: a non-finite score is the MIDPOINT of the range, not 0 and not NaN
    if not np.isfinite(value):
        return result == (floor + ceiling) / 2
    # THE RULE: otherwise the value is clamped into [floor, ceiling]
    return result == max(floor, min(ceiling, value))


_NORMALIZE_CASES = (
    (150.0,),
    (-20.0,),
    (float("nan"),),
    (float("inf"),),
    (50.0,),
    (50.0, 0.0, 100.0),
    (5.0, 10.0, 20.0),
    (0.0, -1.0, 1.0),
)

NORMALIZE_CONTRACT = Contract(
    name="normalize_score", requires=None, ensures=_ensures_normalize, cases=_NORMALIZE_CASES
)


def test_the_three_helper_contracts_hold():
    assert SLOPE_CONTRACT.check(compute_rolling_slope) == len(_SLOPE_CASES)
    assert SAFE_DIVIDE_CONTRACT.check(safe_divide) == len(_DIVIDE_CASES)
    assert NORMALIZE_CONTRACT.check(normalize_score) == len(_NORMALIZE_CASES)


def test_the_slope_drops_nans_and_refuses_short_runs():
    """The discriminating rules: dropna before the fit, and None under three points."""
    assert abs(compute_rolling_slope(pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])) - 1.0) < 1e-12
    assert abs(compute_rolling_slope(pd.Series([5.0] * 10))) < 1e-12
    # [1, nan, 3, 4, 5] -> the four survivors fit a slope of 1.3
    assert abs(compute_rolling_slope(pd.Series([1.0, np.nan, 3.0, 4.0, 5.0])) - 1.3) < 1e-12
    for n in (1, 2, 3):
        assert compute_rolling_slope(pd.Series([float(i) for i in range(n)])) is None, n
    assert compute_rolling_slope(pd.Series([1.0, 2.0, 3.0, 4.0])) is not None, "4 >= max(3, 4)"
    assert compute_rolling_slope(pd.Series([np.nan] * 10)) is None
    assert compute_rolling_slope(None) is None
    # the last `window` values only
    assert abs(compute_rolling_slope(pd.Series([0.0, 0.0, 0.0, 1.0, 2.0, 3.0]), 3) - 1.0) < 1e-12


def test_the_slope_contract_refuses_a_body_that_keeps_the_nans():
    def keeps_nans(series, window: int = 8):
        """The broken shape: the raw values handed to polyfit, NaNs included."""
        if series is None or len(series) < max(3, window // 2):
            return None
        recent = series.iloc[-window:]
        if len(recent) < 3:
            return None
        slope = float(np.polyfit(np.arange(len(recent), dtype=float), recent.values, 1)[0])
        return float(slope) if np.isfinite(slope) else None

    with_nan = pd.Series([1.0, np.nan, 3.0, 4.0, 5.0])
    assert keeps_nans(with_nan) is None, "polyfit propagates the NaN into a NaN slope"
    # tolerance, not equality: numpy gives 1.2999999999999998 on some platforms
    assert abs(compute_rolling_slope(with_nan) - 1.3) < 1e-12
    try:
        SLOPE_CONTRACT.check(keeps_nans)
    except (ContractViolation, ValueError):
        # INTENTIONAL: the clause must refuse the NaN-carrying fit.
        pass
    else:
        raise AssertionError("the clause accepted a fit over NaN values")


def test_safe_divide_guards_zero_tiny_and_nonfinite():
    """The discriminating rule: a `== 0` test divides by 1e-12 and returns 1e12."""
    assert safe_divide(10.0, 2.0) == 5.0
    assert safe_divide(10.0, 0.0) is None
    assert safe_divide(10.0, 0.0, -1.0) == -1.0
    # 1 / 1e-12 is NOT computed: the denominator is under the 1e-9 epsilon
    assert safe_divide(1.0, 1e-12) is None
    assert safe_divide(None, 2.0) is None
    assert safe_divide(1.0, None, 0.0) == 0.0
    assert safe_divide(float("nan"), 1.0) is None
    assert safe_divide(1.0, float("inf")) is None
    assert safe_divide("x", 1.0, 9.0) == 9.0


def test_the_safe_divide_contract_refuses_an_exact_zero_test():
    def zero_only(numerator, denominator, default=None, epsilon: float = 1e-9):
        """The broken shape: only an exact zero is guarded."""
        if numerator is None or denominator is None:
            return default
        try:
            n, d = float(numerator), float(denominator)
        except (TypeError, ValueError):
            return default
        if not np.isfinite(n) or not np.isfinite(d):
            return default
        if d == 0:
            return default
        return n / d

    assert zero_only(1.0, 1e-12) == 1e12, "a plausible 1e12 quotient from a 1e-12 denominator"
    try:
        SAFE_DIVIDE_CONTRACT.check(zero_only)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the epsilon-less guard.
        pass
    else:
        raise AssertionError("the clause accepted an exact-zero-only guard")


def test_normalize_score_clamps_and_sentinels_nan_at_the_midpoint():
    """The discriminating rule: a NaN score reads as NEUTRAL (50), not 0 or NaN."""
    assert normalize_score(150.0) == 100.0
    assert normalize_score(-20.0) == 0.0
    assert normalize_score(50.0) == 50.0
    assert normalize_score(float("nan")) == 50.0
    assert normalize_score(float("inf")) == 50.0
    assert normalize_score(5.0, 10.0, 20.0) == 10.0
    assert normalize_score(0.0, -1.0, 1.0) == 0.0


def test_the_normalize_contract_refuses_a_zero_sentinel_for_nan():
    def nan_is_zero(value: float, floor: float = 0.0, ceiling: float = 100.0) -> float:
        """The broken shape: a missing score collapses to the best case."""
        if not np.isfinite(value):
            return floor
        return max(floor, min(ceiling, value))

    assert nan_is_zero(float("nan")) == 0.0
    try:
        NORMALIZE_CONTRACT.check(nan_is_zero)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the 0.0 sentinel.
        pass
    else:
        raise AssertionError("the clause accepted a 0.0 sentinel for a missing score")
