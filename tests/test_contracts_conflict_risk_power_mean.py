"""R493: two-hundred-and-eighty-fifth contract -- `operator1.features.
conflict_risk`: `_power_mean`, `_fatality_intensity` and the
`_compute_intensity_score` path.

**DEFECT FOUND AND FIXED (R493): `_power_mean` returned a COMPLEX number, and the
scorer then raised `TypeError`.**

`_power_mean`'s docstring says values at or below zero "fall back to the
arithmetic mean rather than raising, since this runs inside a scoring path that
must always return a number". But `(-1.0) ** 0.5` in Python is **`1j`** -- a
complex, not an exception -- so the `except (OverflowError, ValueError,
ZeroDivisionError)` guard never fired. Measured: `_power_mean([-1.0, 1.0], [1,
1], 0.5)` returned **`0.5j`**; `_compute_intensity_score(-5, 10, 0, ...)` then
died on `min(max(0.5j, 0.0), 1.0)` with
**`TypeError: '>' not supported between instances of 'float' and 'complex'`**.
`events_30d / 20.0` has no lower bound, so a negative count is one producer.
Fixed by guarding the domain explicitly (any non-finite or negative value ->
arithmetic mean) and rejecting a complex result.

Measured and pinned:

* `_power_mean([-1.0, 1.0], [1, 1], 0.5)` -> **0.0** (pre-fix: `0.5j`);
  `_compute_intensity_score(-5, ...)` -> **0.0** (pre-fix: `TypeError`);
* the power mean keeps its documented values: `p=1` is the arithmetic mean
  (`[1, 0]` -> 0.5), `p=0.5` on `[1, 0]` -> 0.25 and on `[1, 1]` -> 1.0 (a zero
  component does not collapse the result -- the geometric-mean objection the
  docstring records), `p=2` on `[1, 3]` -> 2.2360679..., empty -> 0.0, zero
  weight total -> 0.0, `p=0` -> the arithmetic mean (3.0 for `[2, 4]`);
* `_fatality_intensity`: `x / (x + k)`, so `x = k` is exactly **0.5**, is
  strictly increasing, and `<= 0` or `k <= 0` -> **0.0**;
* `_compute_intensity_score` on a mid fixture (`events 50, fatalities 100,
  news 5`) -> **0.265**, and the "unavailable dimension is excluded, not counted
  as zero" rule is exercised through the default full-availability path.

**Discriminating case:** a negative value must fall back to the arithmetic mean
(pre-fix it produced a complex and the scorer raised).

NOT pinned here: the network fetchers (`_fetch_ucdp_csv`, `_fetch_gdelt_...`)
and `assess_conflict_risk`.
"""

from __future__ import annotations

import math

from operator1.contracts import Contract, ContractViolation
from operator1.features.conflict_risk import (
    _compute_intensity_score,
    _fatality_intensity,
    _power_mean,
)

_NEG = ([-1.0, 1.0], [1, 1], 0.5)
_MIX = ([1.0, 0.0], [1, 1], 0.5)
_ALL_HIGH = ([1.0, 1.0], [1, 1], 0.5)
_P1 = ([1.0, 0.0], [1, 1], 1.0)
_P2 = ([1.0, 3.0], [1, 1], 2.0)

_PM_CASES = (_NEG, _MIX, _ALL_HIGH, _P1, _P2)

_PM_CONTRACT = Contract(
    name="_power_mean",
    requires=None,
    ensures=lambda _args, _kwargs, result: _pm_ok(result),
    cases=_PM_CASES,
)


def _pm_ok(result) -> bool:
    """A power mean must be a real, finite float -- never a complex."""
    return isinstance(result, float) and math.isfinite(result)


def test_the_power_mean_contract_holds():
    assert _PM_CONTRACT.check(_power_mean) == 5


def test_a_negative_value_falls_back_to_the_arithmetic_mean():
    got = _power_mean([-1.0, 1.0], [1, 1], 0.5)
    assert isinstance(got, float), f"a complex leaked: {got!r}"
    assert got == 0.0


def test_the_scorer_does_not_raise_on_a_negative_count():
    # pre-fix: TypeError: '>' not supported between instances of 'float' and 'complex'
    assert _compute_intensity_score(-5, 10, 0, False, False, False, 0) == 0.0


def test_the_documented_power_mean_values():
    assert _power_mean([1.0, 0.0], [1, 1], 1.0) == 0.5
    assert _power_mean([1.0, 0.0], [1, 1], 0.5) == 0.25
    assert _power_mean([1.0, 1.0], [1, 1], 0.5) == 1.0
    assert abs(_power_mean([1.0, 3.0], [1, 1], 2.0) - 2.23606797749979) < 1e-9
    assert _power_mean([], [], 1.0) == 0.0
    assert _power_mean([1.0], [0.0], 1.0) == 0.0
    assert _power_mean([2.0, 4.0], [1, 1], 0.0) == 3.0


def test_the_fatality_intensity_curve():
    assert _fatality_intensity(500, 500.0) == 0.5
    assert _fatality_intensity(0, 500.0) == 0.0
    assert _fatality_intensity(100, 500.0) < _fatality_intensity(200, 500.0)
    assert _fatality_intensity(10, 0.0) == 0.0


def test_the_intensity_score_fixture():
    assert _compute_intensity_score(50, 100, 100, False, False, False, 5) == 0.265


def test_the_contract_refuses_the_complex_mutation():
    """The pre-fix body: `(x ** p)` with a negative x yields a complex."""

    def unguarded(values, weights, p):
        total_w = sum(weights)
        acc = sum(w * (x**p) for w, x in zip(weights, values, strict=False))
        return (acc / total_w) ** (1.0 / p)

    got = unguarded([-1.0, 1.0], [1, 1], 0.5)
    assert isinstance(got, complex), f"expected the complex leak, got {got!r}"
    try:
        _PM_CONTRACT.check(unguarded)
    except ContractViolation:
        # INTENTIONAL: the clause requires a real finite float.
        pass
    else:
        raise AssertionError("the clause accepted a complex power mean")
    # the real function is a float
    assert isinstance(_power_mean([-1.0, 1.0], [1, 1], 0.5), float)
