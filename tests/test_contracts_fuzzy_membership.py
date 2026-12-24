"""R313: seventy-eighth contract -- the fuzzy membership helpers in `analysis/fuzzy_protection`.

Three small numeric rules the module's own docstrings state, and which the protection
degree (and therefore the fuzzy-protection section of the report) is built from:

* `_sigmoid(x, center, steepness=10)` -- "Smooth sigmoid membership function in [0, 1]."
  Measured: `sigmoid(center, center) == 0.5`, strictly increasing, always in (0, 1).
* `_trapezoidal(x, a, b, c, d)` -- "Returns 0 for x <= a or x >= d, rises linearly from a
  to b, flat 1.0 from b to c, falls linearly from c to d." Measured at the edges: 0 at
  `a`/`d`, 1.0 at `b`/`c`, 0.5 at the midpoints of the slopes.
* `_label_from_degree(degree)` -- "Map protection degree to a human-readable label."
  Measured thresholds: >= 0.8 strongly_protected, >= 0.5 moderately_protected,
  >= 0.25 weakly_protected, else unprotected.

The discriminating case is the **threshold boundaries** for the label: `>=` not `>` --
exactly 0.5 is moderately_protected, and a `>` body would make it weakly_protected (the
boundary case is the one a config value lands on).
"""

from __future__ import annotations

import math

from operator1.analysis.fuzzy_protection import (
    _label_from_degree,
    _sigmoid,
    _trapezoidal,
)
from operator1.contracts import Contract, ContractViolation, checked


def _ensures_sigmoid(args, kwargs, result) -> bool:
    x, center = args[0], args[1]
    steep = args[2] if len(args) > 2 else kwargs.get("steepness", 10.0)
    if not isinstance(result, float):
        return False
    expected = 1.0 / (1.0 + math.exp(-steep * (x - center)))
    return abs(result - expected) < 1e-12


SIGMOID_CONTRACT = Contract(
    name="_sigmoid",
    requires=None,
    ensures=_ensures_sigmoid,
    cases=((0.5, 0.5), (0.0, 0.5), (1.0, 0.5), (0.3, 0.7, 4.0)),
)


def _ensures_trapezoidal(args, kwargs, result) -> bool:
    x, a, b, c, d = args[:5]
    if not isinstance(result, float):
        return False
    if not (0.0 <= result <= 1.0):
        return False
    # the four documented segments
    if x <= a or x >= d:
        return result == 0.0
    if a < x < b:
        return abs(result - (x - a) / (b - a)) < 1e-12
    if b <= x <= c:
        return result == 1.0
    return abs(result - (d - x) / (d - c)) < 1e-12


TRAP_CONTRACT = Contract(
    name="_trapezoidal",
    requires=None,
    ensures=_ensures_trapezoidal,
    cases=(
        (0.0, 1, 2, 3, 4),
        (1.5, 1, 2, 3, 4),
        (2.5, 1, 2, 3, 4),
        (3.5, 1, 2, 3, 4),
        (4.0, 1, 2, 3, 4),
        (2.0, 1, 2, 3, 4),
        (3.0, 1, 2, 3, 4),
    ),
)


def _ensures_label(args, kwargs, result) -> bool:
    degree = args[0]
    if not isinstance(result, str):
        return False
    expected = (
        "strongly_protected"
        if degree >= 0.8
        else "moderately_protected"
        if degree >= 0.5
        else "weakly_protected"
        if degree >= 0.25
        else "unprotected"
    )
    return result == expected


LABEL_CONTRACT = Contract(
    name="_label_from_degree",
    requires=None,
    ensures=_ensures_label,
    cases=tuple((d,) for d in (0.0, 0.24, 0.25, 0.49, 0.5, 0.79, 0.8, 1.0)),
)


def test_the_sigmoid_contract_holds():
    assert SIGMOID_CONTRACT.check(_sigmoid) == len(SIGMOID_CONTRACT.cases)


def test_the_trapezoidal_contract_holds():
    assert TRAP_CONTRACT.check(_trapezoidal) == len(TRAP_CONTRACT.cases)


def test_the_label_contract_holds():
    assert LABEL_CONTRACT.check(_label_from_degree) == len(LABEL_CONTRACT.cases)


def test_sigmoid_at_the_centre_is_one_half():
    assert abs(_sigmoid(0.5, 0.5) - 0.5) < 1e-12


def test_sigmoid_is_monotone_and_in_the_unit_interval():
    xs = [i / 20 for i in range(21)]
    ys = [_sigmoid(x, 0.5) for x in xs]
    assert all(0.0 <= y <= 1.0 for y in ys)
    assert all(ys[i] <= ys[i + 1] for i in range(len(ys) - 1)), "sigmoid is not monotone"


def test_trapezoid_is_zero_outside_and_one_on_the_plateau():
    assert _trapezoidal(0.0, 1, 2, 3, 4) == 0.0
    assert _trapezoidal(4.0, 1, 2, 3, 4) == 0.0
    assert _trapezoidal(2.5, 1, 2, 3, 4) == 1.0


def test_trapezoid_rises_and_falls_linearly():
    assert abs(_trapezoidal(1.5, 1, 2, 3, 4) - 0.5) < 1e-12
    assert abs(_trapezoidal(3.5, 1, 2, 3, 4) - 0.5) < 1e-12


def test_the_label_thresholds_are_inclusive():
    """The discriminating case: exactly 0.5 is moderately_protected (>= not >)."""
    assert _label_from_degree(0.5) == "moderately_protected"
    assert _label_from_degree(0.8) == "strongly_protected"
    assert _label_from_degree(0.25) == "weakly_protected"
    assert _label_from_degree(0.2499) == "unprotected"
    assert _label_from_degree(0.0) == "unprotected"
    assert _label_from_degree(1.0) == "strongly_protected"


def test_the_contract_refuses_two_broken_bodies():
    def strict_greater_thresholds(degree: float) -> str:
        """`>` instead of `>=`: exactly 0.5 becomes weakly_protected."""
        if degree > 0.8:
            return "strongly_protected"
        if degree > 0.5:
            return "moderately_protected"
        if degree > 0.25:
            return "weakly_protected"
        return "unprotected"

    def trapezoid_without_the_plateau(x, a, b, c, d):
        """A triangle: no flat 1.0 between b and c."""
        if x <= a or x >= d:
            return 0.0
        if x < (a + d) / 2:
            return (x - a) / ((a + d) / 2 - a)
        return (d - x) / (d - (a + d) / 2)

    for broken, contract in (
        (strict_greater_thresholds, LABEL_CONTRACT),
        (trapezoid_without_the_plateau, TRAP_CONTRACT),
    ):
        try:
            contract.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(_label_from_degree, LABEL_CONTRACT)
    assert wrapped(0.5) == "moderately_protected"
    assert getattr(wrapped, "__wrapped__", None) is _label_from_degree
