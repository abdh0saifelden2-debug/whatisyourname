"""R353: hundred-and-eighteenth contract -- `derived_variables`: the safe-ratio guard
triple, the fractional-differentiation weights and the R/S Hurst exponent.

The three functions state their rules:

    safe_ratio: "Compute numerator / denominator with safety checks ... Returns
    (result, is_missing, invalid_math): ``result`` is the ratio (null where unsafe).
    ``is_missing`` is 1 where result is null. ``invalid_math`` is 1 where denominator was
    0/tiny/null."

    _frac_diff_weights: "Compute fractional differentiation weights (Lopez de Prado AFML
    Ch.5). Uses a fixed window approach (AFML Snippet 5.3) capped at max_window."

    _hurst_rs: "Hurst exponent via R/S analysis (Nixtla/tsfeatures compact version)."

Measured and pinned:

* **safe_ratio** returns three aligned series: a numerator of 10/20/30/40 over a
  denominator of 2/0/NaN/4 gives **5.0, None, None, 10.0**; `is_missing` and
  `invalid_math` are **1 on both bad-denominator rows** and 0 elsewhere; and a
  **1e-12 denominator** (below `epsilon`) is nulled too;
* **`_frac_diff_weights`** returns `max_window` weights with **`w[-1] == 1.0`** (the
  newest weight is the identity); at **`d = 1.0`** it is the first-difference `[0, 0, -1,
  1]` and at **`d = 0.0`** it is the identity `[0, 0, 0, 1]` (the earlier entries are
  `-0.0`);
* **`_hurst_rs`** is **NaN for fewer than 20 points**, is clipped to **[0, 1]**, and
  measures about **0.48 for iid noise** and **0.99 for a trending series** -- the
  documented R/S behaviour.

**The discriminating case is `safe_ratio`'s epsilon.** A body that only guarded
`denominator == 0` would still return a three-tuple and would publish a ratio of
**1e12 for a 1e-12 denominator** -- the "tiny" case the docstring names explicitly. The
clause pins the null.

NOT pinned here: the many `_compute_*` feature blocks (each reads its own columns and the
frequency context) and `compute_derived_variables`' orchestration.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.features.derived_variables import (
    _frac_diff_weights,
    _hurst_rs,
    safe_ratio,
)

_INDEX = pd.date_range("2024-01-01", periods=4, freq="D")
_NUM = pd.Series([10.0, 20.0, 30.0, 40.0], index=_INDEX)
_DEN = pd.Series([2.0, 0.0, np.nan, 4.0], index=_INDEX)
_TINY_NUM = pd.Series([1.0])
_TINY_DEN = pd.Series([1e-12])


def _ensures_safe_ratio(args, kwargs, result) -> bool:
    numerator, denominator = args[0], args[1]
    epsilon = args[3] if len(args) > 3 else kwargs.get("epsilon", 1e-10)
    if not isinstance(result, tuple) or len(result) != 3:
        return False
    ratio, is_missing, invalid_math = result
    if not all(isinstance(s, pd.Series) for s in (ratio, is_missing, invalid_math)):
        return False
    # THE RULE: a zero, tiny or NaN denominator nulls the ratio and flags invalid_math
    denom_bad = denominator.isna() | (denominator == 0) | (denominator.abs() < epsilon)
    for i in range(len(denominator)):
        if bool(denom_bad.iloc[i]):
            if not pd.isna(ratio.iloc[i]):
                return False
            if int(invalid_math.iloc[i]) != 1:
                return False
            if int(is_missing.iloc[i]) != 1:
                return False
        else:
            if pd.isna(ratio.iloc[i]):
                return False
            if (
                abs(float(ratio.iloc[i]) - float(numerator.iloc[i]) / float(denominator.iloc[i]))
                > 1e-9
            ):
                return False
            if int(invalid_math.iloc[i]) != 0:
                return False
    return True


def _ensures_frac_diff(args, kwargs, result) -> bool:
    order = args[0]
    max_window = args[1] if len(args) > 1 else kwargs.get("max_window", 100)
    if not isinstance(result, np.ndarray):
        return False
    if len(result) != max_window:
        return False
    # THE RULE: the newest weight is the identity
    if abs(float(result[-1]) - 1.0) > 1e-12:
        return False
    # at d = 0 the weights are the identity (all earlier entries zero)
    if order == 0.0:
        return bool(np.allclose(result[:-1], 0.0, atol=1e-12))
    # at d = 1 the weights are the first difference: only the last two are non-zero
    if order == 1.0:
        return bool(
            np.allclose(result[:-2], 0.0, atol=1e-12) and abs(float(result[-2]) + 1.0) < 1e-12
        )
    return True


def _ensures_hurst(args, _kwargs, result) -> bool:
    series = args[0]
    if not isinstance(result, float):
        return False
    # THE RULE: fewer than 20 points is NaN; otherwise the value is clipped to [0, 1]
    if np.asarray(series).size < 20:
        return bool(np.isnan(result))
    if np.isnan(result):
        return True
    return 0.0 <= result <= 1.0


_SAFE_RATIO_CASES = (
    (_NUM, _DEN, "x"),
    (_TINY_NUM, _TINY_DEN, "x"),
    (pd.Series([1.0]), pd.Series([np.nan]), "x"),
)
_FRAC_DIFF_CASES = (
    (0.5, 5),
    (0.0, 4),
    (1.0, 4),
    (0.5, 10),
)
_HURST_CASES = (
    (np.arange(10.0),),
    (np.random.default_rng(0).normal(0, 1, 200),),
)

SAFE_RATIO_CONTRACT = Contract(
    name="safe_ratio", requires=None, ensures=_ensures_safe_ratio, cases=_SAFE_RATIO_CASES
)
FRAC_DIFF_CONTRACT = Contract(
    name="_frac_diff_weights", requires=None, ensures=_ensures_frac_diff, cases=_FRAC_DIFF_CASES
)
HURST_CONTRACT = Contract(
    name="_hurst_rs", requires=None, ensures=_ensures_hurst, cases=_HURST_CASES
)


def test_the_three_contracts_hold():
    assert SAFE_RATIO_CONTRACT.check(safe_ratio) == len(_SAFE_RATIO_CASES)
    assert FRAC_DIFF_CONTRACT.check(_frac_diff_weights) == len(_FRAC_DIFF_CASES)
    assert HURST_CONTRACT.check(_hurst_rs) == len(_HURST_CASES)


def test_the_safe_ratio_nulls_zero_nan_and_tiny_denominators():
    ratio, is_missing, invalid_math = safe_ratio(_NUM, _DEN, "x")
    assert [None if pd.isna(v) else float(v) for v in ratio] == [5.0, None, None, 10.0]
    assert list(is_missing) == [0, 1, 1, 0]
    assert list(invalid_math) == [0, 1, 1, 0]


def test_the_safe_ratio_uses_the_epsilon_guard_not_just_zero():
    """The discriminating rule: a 1e-12 denominator is nulled, not divided."""
    ratio, _, invalid_math = safe_ratio(_TINY_NUM, _TINY_DEN, "x")
    assert pd.isna(ratio.iloc[0]), float(ratio.iloc[0])
    assert int(invalid_math.iloc[0]) == 1


def test_the_fractional_difference_weights_end_at_one_and_reduce_to_the_known_cases():
    weights = _frac_diff_weights(0.5, 5)
    assert len(weights) == 5
    assert abs(float(weights[-1]) - 1.0) < 1e-12
    assert np.allclose(_frac_diff_weights(1.0, 4), [0.0, 0.0, -1.0, 1.0])
    assert np.allclose(_frac_diff_weights(0.0, 4), [0.0, 0.0, 0.0, 1.0])


def test_the_hurst_is_nan_when_short_and_clipped_to_the_unit_interval():
    assert np.isnan(_hurst_rs(np.arange(10.0)))
    rng = np.random.default_rng(0)
    iid = _hurst_rs(rng.normal(0, 1, 200))
    trend = _hurst_rs(np.cumsum(rng.normal(0.5, 0.1, 200)))
    assert 0.0 <= iid <= 1.0
    assert 0.0 <= trend <= 1.0
    assert iid < 0.6 < trend, (iid, trend)


def test_the_contract_refuses_a_body_that_only_guards_exact_zero():
    def zero_only_ratio(numerator, denominator, name, epsilon: float = 1e-10):
        """The pre-contract shortcut: only `denominator == 0` is guarded."""
        denom_bad = denominator.isna() | (denominator == 0)
        result = (numerator / denominator).where(~denom_bad, other=np.nan)
        return result, result.isna().astype(int), denom_bad.astype(int)

    try:
        SAFE_RATIO_CONTRACT.check(zero_only_ratio)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the epsilon-free body.
        pass
    else:
        raise AssertionError("the clause accepted a body that ignores the epsilon guard")
    assert not _ensures_safe_ratio(
        (_TINY_NUM, _TINY_DEN, "x"), {}, zero_only_ratio(_TINY_NUM, _TINY_DEN, "x")
    ), "the clause accepted a ratio of 1e12 for a 1e-12 denominator"
