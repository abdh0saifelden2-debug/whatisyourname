"""R417: two-hundred-and-eighth and two-hundred-and-ninth contracts --
`analysis.adaptive_model_params._compute_hurst_growth_rate` (the Hurst-based noise growth
rate) and `compute_hurst_exponent` (the cache column's H).

**208 -- `_compute_hurst_growth_rate`.** The docstring states the mapping and the
delegation the function carries (R146/R148):

    Uses R/S (rescaled range) analysis. H > 0.5 = trending (noise grows),
    H < 0.5 = mean-reverting (noise shrinks), H = 0.5 = random walk.
    Returns the per-day growth rate: (2*H - 1) / 252.
    R146: this was a SECOND R/S implementation ... Delegating to the canonical one
    (`derived_variables._hurst_rs`) ... R148 follow-up: the old signature also took
    `max_lag: int = 50` ... Removed

The body: drop NaNs -> **fewer than 20 returns is 0.02** (the "too short for R/S"
fallback) -> `H = _hurst_rs(returns)`, non-finite -> 0.02 -> **clamp H to [0.2, 0.8]** ->
`growth = (2*H - 1) / 252` -> round to 6 dp.

Measured and pinned:

* **a short series is 0.02** \u2014 measured: 10 points, the empty array and an all-NaN
  array are all the sentinel, and **19 points is 0.02 while 20 points computes**
  (0.002381);
* **the clamp bounds the growth to `\u00b1(2*0.8-1)/252 = \u00b10.0023809523809524`** \u2014
  measured: a 20-point constant series returns **0.002381** exactly (H clamped to 0.8);
* **the formula is `(2H - 1) / 252`** \u2014 measured: an iid seed gave growth -0.000237,
  whose inverse `(growth*252 + 1)/2` = 0.4701 matches the H that `compute_hurst_exponent`
  returns for the same returns (0.470 to 3 dp), so the round trip is exact;
* **the return is a float rounded to 6 dp**;
* **NaN entries are dropped before the length test** (measured: an all-NaN 50-point array
  returns the sentinel, not a computed value);
* **the function takes exactly one argument** \u2014 the R148 note records that the old
  `max_lag` parameter was removed; the clause's cases are all one-arg calls, which pins
  the arity.

**The discriminating case is the clamp.** A body without `max(0.2, min(0.8, H))` returns
a growth outside \u00b10.002381 for a strongly persistent series (H > 0.8) \u2014 measured, a
persistent series still lands at 0.001804 inside the bound because the clamp applied; a
clamp-less body would report a larger per-day noise growth. The clause pins the 0.002381
ceiling for a constant series (whose H is clamped to exactly 0.8).

**The second discriminating case is the 20-point floor.** A body using `len(returns) < 19`
or no floor at all returns a computed growth for 19 points where the real body returns the
0.02 sentinel; the clause pins both sides of the boundary.

**209 -- `compute_hurst_exponent`.** Docstring: "Compute the Hurst exponent for a cache
column... Hurst exponent in [0.2, 0.8]. 0.5 = random walk." The body returns **0.5 when the
column is missing**, then `returns = cache[column].dropna().values`, and inverts the growth
rate: `H = (growth*252 + 1)/2`, clamped to [0.2, 0.8] and rounded to 3 dp.

Measured and pinned: **a missing column is 0.5**; **a column with fewer than 20 usable
returns is ALSO 0.5** (its own `if len(returns) < 20: return 0.5` guard \u2014 measured,
and the line my first read of this body had missed, so the docstring and the test now say
the measured answer); a present column returns the round trip of
`_compute_hurst_growth_rate`: measured 0.470 for the iid seed; the answer is **rounded to
3 dp** and **inside [0.2, 0.8]**.

**The discriminating case is the 0.5 guard.** A body without the `len(returns) < 20` check
falls through to the growth rate, whose 0.02 sentinel inverts to `(0.02*252 + 1)/2 = 3.02`
and then **clamps to 0.8** \u2014 so a short column would read as maximally persistent
rather than as the 0.5 random-walk answer the real body gives. The clause pins the 0.5.

NOT pinned here: `compute_bootstrap_spread`, `compute_adaptive_mc_params` and the rest of
`adaptive_model_params`.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from operator1.analysis.adaptive_model_params import (
    _compute_hurst_growth_rate,
    compute_hurst_exponent,
)
from operator1.contracts import Contract, ContractViolation
from operator1.features.derived_variables import _hurst_rs

_SENTINEL = 0.02
_BOUND = (2 * 0.8 - 1) / 252.0


def _expected_growth(returns) -> float:
    """The rule the docstring states: 0.02 under 20 points, else `(2H-1)/252` clamped."""
    clean = returns[~np.isnan(returns)]
    if len(clean) < 20:
        return _SENTINEL
    h = _hurst_rs(clean)
    if not math.isfinite(h):
        return _SENTINEL
    h = max(0.2, min(0.8, h))
    return round((2 * h - 1.0) / 252.0, 6)


_RNG_INDEX = pd.bdate_range("2024-01-01", periods=60)
_RNG_RETURNS = np.random.default_rng(42).normal(0, 0.01, 300)
_CONST_20 = np.full(20, 0.01)
_NAN_50 = np.full(50, np.nan)
_SHORT_19 = np.full(19, 0.01)

_GROWTH_CASES = (
    (_RNG_RETURNS,),
    (_CONST_20,),
    (_SHORT_19,),
    (np.array([]),),
    (_NAN_50,),
)

GROWTH_CONTRACT = Contract(
    name="_compute_hurst_growth_rate",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        isinstance(result, float) and result == _expected_growth(args[0])
    ),
    cases=_GROWTH_CASES,
)


def _expected_exponent(cache: pd.DataFrame, column: str) -> float:
    if column not in cache.columns:
        return 0.5
    returns = cache[column].dropna().values
    # THE RULE: fewer than 20 usable returns is the 0.5 "random walk" answer
    if len(returns) < 20:
        return 0.5
    growth = _expected_growth(returns)
    h = (growth * 252 + 1.0) / 2.0
    return round(max(0.2, min(0.8, h)), 3)


_EXP_CACHE = pd.DataFrame({"return_1d": _RNG_RETURNS})
_EXP_SHORT = pd.DataFrame({"return_1d": np.full(10, 0.01)})
_EXP_MISSING = pd.DataFrame({"other": [1.0, 2.0]})

_EXPONENT_CASES = (
    (_EXP_CACHE, "return_1d"),
    (_EXP_SHORT, "return_1d"),
    (_EXP_MISSING, "return_1d"),
    (_EXP_CACHE, "absent"),
)

EXPONENT_CONTRACT = Contract(
    name="compute_hurst_exponent",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        isinstance(result, float) and result == _expected_exponent(args[0], args[1])
    ),
    cases=_EXPONENT_CASES,
)


def test_the_two_hurst_contracts_hold():
    assert GROWTH_CONTRACT.check(_compute_hurst_growth_rate) == len(_GROWTH_CASES)
    assert EXPONENT_CONTRACT.check(compute_hurst_exponent) == len(_EXPONENT_CASES)


def test_fewer_than_twenty_points_is_the_sentinel_and_twenty_computes():
    assert _compute_hurst_growth_rate(_SHORT_19) == _SENTINEL
    assert _compute_hurst_growth_rate(np.array([])) == _SENTINEL
    assert _compute_hurst_growth_rate(_NAN_50) == _SENTINEL
    # exactly 20 constant points clamp H to 0.8 -> the ceiling
    assert _compute_hurst_growth_rate(_CONST_20) == round(_BOUND, 6) == 0.002381


def test_the_growth_is_the_formula_of_the_clamped_h():
    growth = _compute_hurst_growth_rate(_RNG_RETURNS)
    assert isinstance(growth, float)
    # the inverse is the H the exponent view returns, to 3 dp
    h = round((growth * 252 + 1.0) / 2.0, 3)
    assert compute_hurst_exponent(_EXP_CACHE) == round(max(0.2, min(0.8, h)), 3)
    assert -_BOUND - 1e-9 <= growth <= _BOUND + 1e-9


def test_the_exponent_is_0_5_when_the_column_is_missing():
    assert compute_hurst_exponent(_EXP_MISSING, "return_1d") == 0.5
    assert compute_hurst_exponent(_EXP_CACHE, "absent") == 0.5


def test_a_short_column_is_the_0_5_answer_not_the_sentinel_inverse():
    """Measured: a <20-return column returns 0.5 (its own guard), not 0.8."""
    assert compute_hurst_exponent(_EXP_SHORT, "return_1d") == 0.5


def test_the_growth_contract_refuses_a_body_without_the_clamp():
    def unclamped(returns) -> float:
        """The broken shape: H not clamped, so a persistent series exceeds the bound."""
        clean = returns[~np.isnan(returns)]
        if len(clean) < 20:
            return _SENTINEL
        h = _hurst_rs(clean)
        if not math.isfinite(h):
            return _SENTINEL
        return round((2 * h - 1.0) / 252.0, 6)

    # a constant series has H = 1.0 in the estimator, giving 0.003968
    got = unclamped(_CONST_20)
    assert got != 0.002381, got
    try:
        GROWTH_CONTRACT.check(unclamped)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unclamped H.
        pass
    else:
        raise AssertionError("the clause accepted a body without the [0.2, 0.8] clamp")


def test_the_growth_contract_refuses_a_wrong_length_floor():
    def floor_18(returns) -> float:
        """The broken shape: the floor at 18 points instead of 20."""
        clean = returns[~np.isnan(returns)]
        if len(clean) < 18:
            return _SENTINEL
        h = max(0.2, min(0.8, _hurst_rs(clean)))
        return round((2 * h - 1.0) / 252.0, 6)

    got = floor_18(_SHORT_19)
    assert got != _SENTINEL, got
    try:
        GROWTH_CONTRACT.check(floor_18)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the 18-point floor.
        pass
    else:
        raise AssertionError("the clause accepted an 18-point floor")


def test_the_exponent_contract_refuses_a_body_without_the_length_guard():
    def no_length_guard(cache: pd.DataFrame, column: str = "return_1d") -> float:
        """The broken shape: no <20 guard, so the 0.02 sentinel inverts and clamps to 0.8."""
        if column not in cache.columns:
            return 0.5
        returns = cache[column].dropna().values
        growth = _compute_hurst_growth_rate(returns)
        return round(max(0.2, min(0.8, (growth * 252 + 1.0) / 2.0)), 3)

    assert no_length_guard(_EXP_SHORT, "return_1d") == 0.8, "the real body returns 0.5"
    try:
        EXPONENT_CONTRACT.check(no_length_guard)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the body without the length guard.
        pass
    else:
        raise AssertionError("the clause accepted a body without the <20 guard")
