"""R435: two-hundred-and-twenty-seventh contract -- the Hurst pair
`analysis.adaptive_model_params._compute_hurst_growth_rate` and
`analysis.adaptive_model_params.compute_hurst_exponent`.

`_compute_hurst_growth_rate(returns) -> float`: drop NaN; fewer than 20 valid
points -> **0.02** ("too short for R/S"); delegates to
`features.derived_variables._hurst_rs` (the R146 fix -- this estimator was the
biased duplicate, +0.111 on iid, and now agrees with the cache column's
canonical); non-finite H -> **0.02**; H clamped **[0.2, 0.8]**; growth =
`round((2*H - 1)/252, 6)`.

`compute_hurst_exponent(cache, column="return_1d") -> float`: missing column ->
**0.5**; fewer than 20 valid points -> **0.5**; otherwise
`H = (growth*252 + 1)/2`, clamped **[0.2, 0.8]**, rounded 3 dp.

Measured and pinned (frame: default_rng(17), 500-point iid / cumsum):

* iid: growth **0.001133**, H **0.643** (the canonical _hurst_rs value);
* integrated (cumsum): growth **0.002381**, H **0.8** (the upper clamp);
* fewer than 20 points: growth **0.02**, H **0.5**;
* a constant 50-point series: growth **0.02** (R/S of a zero-variance series is
  non-finite -> the 0.02 safety), H **0.8** -- the growth 0.02 roundtrips
  through `(0.02*252+1)/2 = 3.02` and clamps to 0.8. Recorded behavior, not a
  defect: same family as R420's "constant nonzero series acf = 1.0";
* the same constant series as a [1.0, nan]*30 frame -> growth **0.02**, H **0.8**
  (dropna leaves only the constant 1.0s);
* missing `column` -> **0.5**; a custom column name is honored
  (`compute_hurst_exponent(df, "myret")` == the return_1d value on the same
  data -> **0.643**).

**RECORDED, not a defect:** a genuinely non-numeric `return_1d` column raises
`TypeError` from `np.isnan` (object dtype). The whole module follows this
convention -- `compute_adaptive_participation_rate` and `compute_calibrated_
confidence` also crash on non-numeric input; the production cache always emits
numeric returns, so no reachable call site hits it. Not fixed here to avoid an
inconsistent one-off guard.

**Discriminating cases:** the exact iid delegation values (R146), the 0.8
clamp on integrated/constant data, the 0.02 / 0.5 short-data guards, and the
custom-column path.

NOT pinned here: `compute_bootstrap_spread` and the rest of the module.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from operator1.analysis.adaptive_model_params import (
    _compute_hurst_growth_rate,
    compute_hurst_exponent,
)
from operator1.contracts import Contract, ContractViolation
from operator1.features.derived_variables import _hurst_rs

_RNG = np.random.default_rng(17)
_IID = _RNG.normal(0, 1, 500)
_TREND = np.cumsum(_RNG.normal(0, 1, 500))
_SHORT = np.arange(10.0)
_CONST = np.ones(50)
_NAN_CONST = np.array([1.0, np.nan] * 30)

_FRAME_IID = pd.DataFrame({"return_1d": _IID})
_FRAME_TREND = pd.DataFrame({"return_1d": _TREND})
_FRAME_SHORT = pd.DataFrame({"return_1d": _SHORT})
_FRAME_CONST = pd.DataFrame({"return_1d": _CONST})
_FRAME_NAN_CONST = pd.DataFrame({"return_1d": _NAN_CONST})
_FRAME_MISSING = pd.DataFrame({"other": _IID})
_FRAME_CUSTOM = pd.DataFrame({"myret": _IID})


def _expected_growth(returns) -> float:
    arr = np.asarray(returns, dtype=float)
    arr = arr[~np.isnan(arr)]
    if len(arr) < 20:
        return 0.02
    H = _hurst_rs(arr)
    if not math.isfinite(H):
        return 0.02
    H = max(0.2, min(0.8, H))
    return round((2 * H - 1.0) / 252.0, 6)


def _expected_hx(cache: pd.DataFrame, column: str = "return_1d") -> float:
    if column not in cache.columns:
        return 0.5
    returns = cache[column].dropna().values
    if len(returns) < 20:
        return 0.5
    growth = _expected_growth(returns)
    H = (growth * 252 + 1.0) / 2.0
    return round(max(0.2, min(0.8, H)), 3)


_CASES = (
    (_FRAME_IID,),
    (_FRAME_TREND,),
    (_FRAME_SHORT,),
    (_FRAME_CONST,),
    (_FRAME_NAN_CONST,),
    (_FRAME_MISSING,),
    (_FRAME_CUSTOM, "myret"),
)

HURST_CONTRACT = Contract(
    name="compute_hurst_exponent",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected_hx(*args),
    cases=_CASES,
)


def test_the_hurst_contract_holds():
    assert HURST_CONTRACT.check(compute_hurst_exponent) == len(_CASES)


def test_the_growth_rate_reproduces():
    assert _compute_hurst_growth_rate(_IID) == 0.001133
    assert _compute_hurst_growth_rate(_TREND) == 0.002381
    assert _compute_hurst_growth_rate(_SHORT) == 0.02
    assert _compute_hurst_growth_rate(_CONST) == 0.02
    assert _compute_hurst_growth_rate(_NAN_CONST) == 0.02


def test_the_hurst_exponent_reproduces():
    assert compute_hurst_exponent(_FRAME_IID) == 0.643
    assert compute_hurst_exponent(_FRAME_TREND) == 0.8
    assert compute_hurst_exponent(_FRAME_SHORT) == 0.5
    assert compute_hurst_exponent(_FRAME_CONST) == 0.8
    assert compute_hurst_exponent(_FRAME_NAN_CONST) == 0.8
    assert compute_hurst_exponent(_FRAME_MISSING) == 0.5
    assert compute_hurst_exponent(_FRAME_CUSTOM, "myret") == 0.643


def test_the_growth_rate_agrees_with_the_canonical_estimator():
    """R146: the growth rate must be R146's delegation, not the biased duplicate."""
    for arr in (_IID, _TREND):
        H = max(0.2, min(0.8, _hurst_rs(arr)))
        assert _compute_hurst_growth_rate(arr) == round((2 * H - 1.0) / 252.0, 6)
    # A non-finite canonical H (zero-variance series) must hit the 0.02 safety,
    # not propagate NaN.
    assert not math.isfinite(_hurst_rs(_CONST))
    assert _compute_hurst_growth_rate(_CONST) == 0.02


def test_the_non_numeric_column_is_recorded_not_fixed():
    """RECORDED: object-dtype columns raise TypeError (module-wide convention)."""
    with pytest.raises(TypeError):
        compute_hurst_exponent(pd.DataFrame({"return_1d": ["a"] * 30}))


def test_the_contract_refuses_the_unclamped_mutation():
    def unclamped(cache: pd.DataFrame, column: str = "return_1d"):
        """Bad: no [0.2, 0.8] clamp on the exponent."""
        if column not in cache.columns:
            return 0.5
        returns = cache[column].dropna().values
        if len(returns) < 20:
            return 0.5
        growth = _compute_hurst_growth_rate(returns)
        return round((growth * 252 + 1.0) / 2.0, 3)

    # The CONST series: growth 0.02 roundtrips to 3.02 unclamped, 0.8 clamped.
    assert compute_hurst_exponent(_FRAME_CONST) == 0.8
    assert unclamped(_FRAME_CONST) == 3.02
    assert unclamped(_FRAME_CONST) != compute_hurst_exponent(_FRAME_CONST)
    try:
        HURST_CONTRACT.check(unclamped)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse an unclamped exponent.
        pass
    else:
        raise AssertionError("the clause accepted an unclamped Hurst exponent")


def test_the_contract_refuses_the_wrong_missing_default_mutation():
    def wrong_missing(cache: pd.DataFrame, column: str = "return_1d"):
        """Bad: the missing-column default is 0.0 instead of 0.5."""
        if column not in cache.columns:
            return 0.0
        returns = cache[column].dropna().values
        if len(returns) < 20:
            return 0.5
        growth = _compute_hurst_growth_rate(returns)
        H = (growth * 252 + 1.0) / 2.0
        return round(max(0.2, min(0.8, H)), 3)

    assert wrong_missing(_FRAME_MISSING) != compute_hurst_exponent(_FRAME_MISSING)
    try:
        HURST_CONTRACT.check(wrong_missing)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the wrong missing-column default.
        pass
    else:
        raise AssertionError("the clause accepted the wrong missing-column default")
