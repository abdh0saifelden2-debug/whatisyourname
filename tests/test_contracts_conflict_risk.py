"""R371: hundred-and-thirty-sixth contract -- `conflict_risk`'s saturating fatality curve
and the weighted power mean that replaced the geometric one.

The two docstrings state the formulas and the reasoning:

    _fatality_intensity: "Saturating hyperbola for 30-day fatalities: ``x / (x + k)``. A
    positive slope at every point, so distinct death counts never collapse to the same
    value; bounded in [0, 1) with no clamp. ``saturate_at`` is the half-intensity point --
    at ``x = k`` the term is exactly 0.5."

    _power_mean: "``(sum(w_i * x_i**p)) ** (1/p)`` ... ``p = 1`` is the arithmetic mean
    ... Any ``p < 1`` is **non-compensatory** ... The geometric mean in its literal product
    form was rejected: a single zero component collapses the whole result to zero ... ``p``
    must be positive. Values at or below zero, and non-finite inputs, fall back to the
    arithmetic mean rather than raising."

Measured and pinned:

* `_fatality_intensity`: **`x = k` is exactly 0.5** (100/200), 300 against k=100 gives
  **0.75**, x=0 gives 0.0, and a **non-positive x or k gives 0.0**;
* `_power_mean`: **p=1 is the weighted arithmetic mean** (weights 1:3 on 10 and 20 ->
  **17.5**), **p=2 is the quadratic mean** (3 and 4 -> **3.5355** = sqrt(12.5));
  **p<=0 falls back to the arithmetic mean** (15.0 for both p=0 and p=-1); and the
  documented **non-collapse property**: with p=2 a **zero component does not collapse the
  mean** (`[0, 10]` -> **7.0711**, not 0.0 -- the reason the geometric form was rejected);
  an empty list or a zero weight total gives **0.0**.

**The discriminating case is the p<=0 fallback and the zero-component property.** A body
that returned 0.0 for p<=0 (or raised) still returns a dict-free float and would crash the
scoring path the docstring says "must always return a number"; and a body that used the
geometric product form would collapse `[0, 10]` to 0.0, making a sanctioned-but-peaceful
country indistinguishable from a peaceful one. The clause pins both.

NOT pinned here: the network fetchers (`_fetch_ucdp_*`, `_fetch_gdelt_conflict_news`),
`_compute_intensity_score`'s signal weights and `assess_conflict_risk`'s orchestration.
"""

from __future__ import annotations

import math

import pytest

from operator1.contracts import Contract, ContractViolation
from operator1.features.conflict_risk import _fatality_intensity, _power_mean


def _ensures_fatality(args, _kwargs, result) -> bool:
    fatalities, saturate_at = args[0], args[1]
    if not isinstance(result, float):
        return False
    # THE RULE: a non-positive x or k answers 0.0, never a division error
    if fatalities <= 0 or saturate_at <= 0:
        return result == 0.0
    if not 0.0 <= result < 1.0:
        return False
    # THE RULE: x / (x + k), with x == k exactly 0.5
    return abs(result - fatalities / (fatalities + saturate_at)) < 1e-15


def _ensures_power_mean(args, _kwargs, result) -> bool:
    values, weights, p = args[0], args[1], args[2]
    if not isinstance(result, float):
        return False
    if not values:
        return result == 0.0
    total_w = sum(weights)
    if total_w <= 0:
        return result == 0.0
    # THE RULE: p <= 0 or non-finite falls back to the arithmetic mean
    if p <= 0 or not math.isfinite(p):
        return (
            abs(result - sum(w * x for w, x in zip(weights, values, strict=False)) / total_w)
            < 1e-12
        )
    acc = sum(w * (x**p) for w, x in zip(weights, values, strict=False))
    try:
        expected = (acc / total_w) ** (1.0 / p)
    except (OverflowError, ValueError, ZeroDivisionError):
        return True
    return abs(result - expected) < 1e-9


_FATALITY_CASES = (
    (0, 100.0),
    (100, 100.0),
    (300, 100.0),
    (-5, 100.0),
    (100, 0.0),
    (7, 3.5),
)
_POWER_MEAN_CASES = (
    ([10.0, 20.0], [1.0, 1.0], 1.0),
    ([3.0, 4.0], [1.0, 1.0], 2.0),
    ([10.0, 20.0], [1.0, 3.0], 1.0),
    ([10.0, 20.0], [1.0, 1.0], 0.0),
    ([10.0, 20.0], [1.0, 1.0], -1.0),
    ([0.0, 10.0], [1.0, 1.0], 2.0),
    ([], [], 1.0),
    ([1.0], [0.0], 1.0),
    ([10.0, 20.0], [1.0, 1.0], float("nan")),
)

FATALITY_CONTRACT = Contract(
    name="_fatality_intensity", requires=None, ensures=_ensures_fatality, cases=_FATALITY_CASES
)
POWER_MEAN_CONTRACT = Contract(
    name="_power_mean", requires=None, ensures=_ensures_power_mean, cases=_POWER_MEAN_CASES
)


def test_the_two_contracts_hold():
    assert FATALITY_CONTRACT.check(_fatality_intensity) == len(_FATALITY_CASES)
    assert POWER_MEAN_CONTRACT.check(_power_mean) == len(_POWER_MEAN_CASES)


def test_the_fatality_curve_has_its_half_intensity_at_k():
    assert _fatality_intensity(100, 100.0) == 0.5
    assert abs(_fatality_intensity(300, 100.0) - 0.75) < 1e-12
    assert _fatality_intensity(0, 100.0) == 0.0
    assert _fatality_intensity(-5, 100.0) == 0.0
    assert _fatality_intensity(100, 0.0) == 0.0


def test_the_fatality_curve_is_strictly_increasing_and_bounded():
    previous = 0.0
    for x in (1, 5, 50, 500, 5000):
        value = _fatality_intensity(x, 100.0)
        assert value > previous, (x, value, previous)
        assert 0.0 <= value < 1.0
        previous = value


def test_p_one_is_the_weighted_arithmetic_mean():
    assert abs(_power_mean([10.0, 20.0], [1.0, 1.0], 1.0) - 15.0) < 1e-12
    assert abs(_power_mean([10.0, 20.0], [1.0, 3.0], 1.0) - 17.5) < 1e-12


def test_p_two_is_the_quadratic_mean():
    assert abs(_power_mean([3.0, 4.0], [1.0, 1.0], 2.0) - 3.5355) < 1e-3


def test_a_non_positive_p_falls_back_to_the_arithmetic_mean():
    """The discriminating rule: it must always return a number, never raise."""
    assert _power_mean([10.0, 20.0], [1.0, 1.0], 0.0) == 15.0
    assert _power_mean([10.0, 20.0], [1.0, 1.0], -1.0) == 15.0
    assert _power_mean([10.0, 20.0], [1.0, 1.0], float("nan")) == 15.0


def test_a_zero_component_does_not_collapse_the_power_mean():
    """The docstring's reason for rejecting the geometric form."""
    got = _power_mean([0.0, 10.0], [1.0, 1.0], 2.0)
    assert abs(got - math.sqrt(50.0)) < 1e-9, got
    assert got > 0.0, "a zero component collapsed the mean (the geometric form)"


def test_an_empty_input_or_zero_weight_total_is_zero():
    assert _power_mean([], [], 1.0) == 0.0
    assert _power_mean([1.0], [0.0], 1.0) == 0.0


def test_the_contract_refuses_a_body_that_raises_on_a_non_positive_p():
    def raises_on_p(values, weights, p):
        """The pre-contract shortcut: `1/p` unguarded, so p=0 raises."""
        total = sum(weights)
        if not values:
            return 0.0
        if total <= 0:
            return 0.0
        acc = sum(w * (x**p) for w, x in zip(values, weights, strict=False))
        return (acc / total) ** (1.0 / p)

    try:
        POWER_MEAN_CONTRACT.check(raises_on_p)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body that raises on p=0.
        pass
    else:
        raise AssertionError("the clause accepted a body with an unguarded 1/p")
    # `pytest.raises` rather than a bare `except ...: pass`: skill_review flagged the
    # earlier form as a silent handler (a genuine catch on MY code, not a false positive).
    with pytest.raises(ZeroDivisionError):
        raises_on_p([10.0, 20.0], [1.0, 1.0], 0.0)
    assert _power_mean([10.0, 20.0], [1.0, 1.0], 0.0) == 15.0
