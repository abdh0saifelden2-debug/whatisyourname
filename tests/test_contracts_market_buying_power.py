"""R478: two-hundred-and-seventieth contract -- `operator1.features.
market_buying_power`'s five helpers.

These read the SAME percent-unit macro inputs as R477's `macro_alignment`, and
this module converts correctly (`inflation_rate / 100.0`), so it is the contrast
case for that fix.

* `_compute_pce_momentum(macro_data)`: no data -> `(None, 0.0)`; GDP growth with
  >= 2 observations -> `(latest, clip(latest / 100, -1, 1))`, **but the momentum
  is 0.0 when `abs(latest) >= 50`** (the guard against a unit mix-up).
* `_compute_inflation_drag(macro_data)`: `> 5` -> `-0.5 - (x - 5) * 0.05`;
  `> 3` -> `-(x - 2) * 0.15`; `> 0` -> `0.0`; `<= 0` -> `min(0.1, |x| * 0.05)`;
  no data -> 0.0.
* `_compute_unemployment_impact(macro_data)`: needs >= 2 observations;
  `clip(-max(0, latest - 5.0) * 0.1 + -(latest - prev) * 0.2, -1.0, 0.2)`.
* `_compute_interest_rate_impact(macro_data)`: needs >= 2 observations;
  `clip(-max(0, latest - 3.0) * 0.05 + -(latest - prev) * 0.1, -0.5, 0.2)`.
* `_compute_real_revenue_growth(cache, macro_data)`: `None` when `revenue` is
  absent or has fewer than 60 rows; nominal growth `latest / at(-252) - 1` (or
  the first row), `None` when either is `<= 0`; the real growth subtracts
  `inflation_rate_yoy / 100.0` when macro data is available.

Measured and pinned:

* PCE: no data -> `(None, 0.0)`; `gdp_growth` [2.0, 2.5] -> **(2.5, 0.025)**;
  [100, 150] -> **(150.0, 0.0)** (the `>= 50` guard);
* inflation drag: 6.0 -> **-0.55**, 4.0 -> **-0.3**, 2.0 -> **0.0**, -1.0 ->
  **0.05**;
* unemployment [4.0, 6.0] -> **-0.5**; rates [3.0, 5.0] -> **-0.3**;
* real revenue growth: a 261-row series (first 10 = 100, rest = 110) ->
  **0.075** with 2.5% inflation, **0.10** without macro; a 2-row revenue
  column -> None.

**Discriminating cases:** the `abs(latest) >= 50` momentum guard, the four
inflation-drag branches, and the `/100` in the real-growth subtraction.

NOT pinned here: `compute_market_buying_power` (the frame wrapper).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.features.market_buying_power import (
    _compute_inflation_drag,
    _compute_interest_rate_impact,
    _compute_pce_momentum,
    _compute_real_revenue_growth,
    _compute_unemployment_impact,
)

_ARR = np.full(261, 110.0)
_ARR[:10] = 100.0
_CACHE = pd.DataFrame({"revenue": _ARR})
_SHORT = pd.DataFrame({"revenue": [1.0, 2.0]})
_INFL = {"inflation_rate_yoy": pd.Series([2.5])}


def _close(a, b, tol=1e-9) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) <= tol


_PCE_CASES = (
    (None, 0.0),
    ({"gdp_growth": pd.Series([2.0, 2.5])}, 0.025),
    ({"gdp_growth": pd.Series([100.0, 150.0])}, 0.0),
)
_PCE_EXPECTED = {id(c[0]): c[1] for c in _PCE_CASES}

_PCE_CONTRACT = Contract(
    name="_compute_pce_momentum",
    requires=None,
    ensures=lambda args, _kwargs, result: _close(result[1], _PCE_EXPECTED[id(args[0])]),
    cases=tuple((c[0],) for c in _PCE_CASES),
)

_DRAG_KEYS = {"inflation 6": -0.55, "inflation 4": -0.3, "inflation 2": 0.0, "inflation -1": 0.05}
_DRAG_CASES = (
    (None, 0.0),
    ({"inflation_rate_yoy": pd.Series([6.0])}, -0.55),
    ({"inflation_rate_yoy": pd.Series([4.0])}, -0.3),
    ({"inflation_rate_yoy": pd.Series([2.0])}, 0.0),
    ({"inflation_rate_yoy": pd.Series([-1.0])}, 0.05),
)


def _drag_expected(macro_data):
    if macro_data is None:
        return 0.0
    value = float(macro_data["inflation_rate_yoy"].iloc[-1])
    return {6.0: -0.55, 4.0: -0.3, 2.0: 0.0, -1.0: 0.05}[value]


_DRAG_CONTRACT = Contract(
    name="_compute_inflation_drag",
    requires=None,
    ensures=lambda args, _kwargs, result: _close(result, _drag_expected(args[0])),
    cases=tuple((c[0],) for c in _DRAG_CASES),
)

_UNEMP_CONTRACT = Contract(
    name="_compute_unemployment_impact",
    requires=None,
    ensures=lambda args, _kwargs, result: _close(result, -0.5),
    cases=(({"unemployment_rate": pd.Series([4.0, 6.0])},),),
)

_RATE_CONTRACT = Contract(
    name="_compute_interest_rate_impact",
    requires=None,
    ensures=lambda args, _kwargs, result: _close(result, -0.3),
    cases=(({"interest_rate": pd.Series([3.0, 5.0])},),),
)

_RRG_CONTRACT = Contract(
    name="_compute_real_revenue_growth",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        _close(result, 0.075 if args[1] else 0.10) if args[0] is _CACHE else result is None
    ),
    cases=((_CACHE, _INFL), (_CACHE, None), (_SHORT, None)),
)


def test_the_pce_contract_holds():
    assert _PCE_CONTRACT.check(_compute_pce_momentum) == 3


def test_the_pce_contract_refuses_a_body_with_the_wrong_momentum():
    """Clause 24 / Rattle: break the body on purpose and the CLAUSE must refuse it.

    A body that returns a constant momentum of 0.01 is wrong for the
    ``[2.0, 2.5]`` case, whose expected momentum is 0.025. The clause must raise.
    """

    def broken_body(macro_data):
        latest, _momentum = _compute_pce_momentum(macro_data)
        return (latest, 0.01)

    try:
        _PCE_CONTRACT.check(broken_body)
    except ContractViolation as exc:
        # INTENTIONAL: the raise IS the evidence.
        assert "ensures violated" in str(exc)
    else:
        raise AssertionError("the clause accepted a body with the wrong momentum")


def test_the_pce_momentum_and_guard():
    assert _compute_pce_momentum(None) == (None, 0.0)
    latest, mom = _compute_pce_momentum({"gdp_growth": pd.Series([2.0, 2.5])})
    assert latest == 2.5 and abs(mom - 0.025) < 1e-9
    latest, mom = _compute_pce_momentum({"gdp_growth": pd.Series([100.0, 150.0])})
    assert latest == 150.0 and mom == 0.0


def test_the_inflation_drag_contract_holds():
    assert _DRAG_CONTRACT.check(_compute_inflation_drag) == 5


def test_the_inflation_drag_branches():
    assert _compute_inflation_drag(None) == 0.0
    assert abs(_compute_inflation_drag({"inflation_rate_yoy": pd.Series([6.0])}) + 0.55) < 1e-9
    assert abs(_compute_inflation_drag({"inflation_rate_yoy": pd.Series([4.0])}) + 0.3) < 1e-9
    assert _compute_inflation_drag({"inflation_rate_yoy": pd.Series([2.0])}) == 0.0
    assert abs(_compute_inflation_drag({"inflation_rate_yoy": pd.Series([-1.0])}) - 0.05) < 1e-9


def test_the_unemployment_and_rate_contracts_hold():
    assert _UNEMP_CONTRACT.check(_compute_unemployment_impact) == 1
    assert _RATE_CONTRACT.check(_compute_interest_rate_impact) == 1


def test_the_unemployment_and_rate_values():
    assert (
        abs(_compute_unemployment_impact({"unemployment_rate": pd.Series([4.0, 6.0])}) + 0.5) < 1e-9
    )
    assert abs(_compute_interest_rate_impact({"interest_rate": pd.Series([3.0, 5.0])}) + 0.3) < 1e-9
    assert _compute_unemployment_impact(None) == 0.0
    assert _compute_interest_rate_impact(None) == 0.0


def test_the_real_revenue_growth_contract_holds():
    assert _RRG_CONTRACT.check(_compute_real_revenue_growth) == 3


def test_the_real_revenue_growth_subtracts_inflation_as_a_fraction():
    # nominal 110/100 - 1 = 0.10; minus 2.5/100 = 0.075 (NOT 0.10 - 2.5)
    got = _compute_real_revenue_growth(_CACHE, _INFL)
    assert abs(got - 0.075) < 1e-9
    assert abs(_compute_real_revenue_growth(_CACHE, None) - 0.10) < 1e-9
    assert _compute_real_revenue_growth(_SHORT, None) is None
