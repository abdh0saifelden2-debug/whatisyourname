"""R474: two-hundred-and-sixtieth-plus-five contract (R474) -- `operator1.
features.macro_quadrant._classify_quadrant` and `_extract_yearly_value`.

`_classify_quadrant(growth_vs_trend, inflation_vs_target)`: NaN in either input
-> **"unknown"**; else the booleans are **`>= 0`** (so 0.0 counts as high):
high growth + low inflation -> **goldilocks**; high growth + high inflation ->
**reflation**; low growth + high inflation -> **stagflation**; low growth + low
inflation -> **deflation**. `QUADRANT_NUMERIC` maps goldilocks 0, reflation 1,
stagflation 2, deflation 3.

`_extract_yearly_value(macro_data, indicator_name)`: `None` when the macro data
is None, has no `.indicators` dict, the indicator is missing, the frame is empty,
or the frame lacks the `year`/`value` columns; otherwise a Series indexed by
year with `name == "year"`.

Measured and pinned:

* (0.5, -0.5) -> goldilocks; (0.5, 0.5) -> reflation; (-0.5, 0.5) ->
  stagflation; (-0.5, -0.5) -> deflation; **(0.0, 0.0) -> reflation** (the
  `>= 0` boundary); NaN in either -> unknown;
* the three-row `{year: 2020..2022, value: 1..3}` frame -> `{2020: 1.0, 2021:
  2.0, 2022: 3.0}` with index name `year`;
* None macro / no `.indicators` / a non-dict `.indicators` / a missing key / an
  empty frame / a frame without `year`+`value` -> **None**;
* `QUADRANT_NUMERIC == {goldilocks: 0, reflation: 1, stagflation: 2, deflation:
  3}`.

**Discriminating cases:** the `>= 0` boundary at (0, 0), the NaN -> unknown rule,
and the six None exits of the extractor.

NOT pinned here: `compute_macro_quadrant`.
"""

from __future__ import annotations

import math
from types import SimpleNamespace

import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.features.macro_quadrant import (
    QUADRANT_NUMERIC,
    _classify_quadrant,
    _extract_yearly_value,
)

_NAN = float("nan")

_QUAD_CASES = (
    ((0.5, -0.5), "goldilocks"),
    ((0.5, 0.5), "reflation"),
    ((-0.5, 0.5), "stagflation"),
    ((-0.5, -0.5), "deflation"),
    ((0.0, 0.0), "reflation"),
    ((_NAN, 1.0), "unknown"),
    ((1.0, _NAN), "unknown"),
)

_QUAD_CONTRACT = Contract(
    name="_classify_quadrant",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _QUAD_EXPECTED[args],
    cases=tuple(args for args, _ in _QUAD_CASES),
)
_QUAD_EXPECTED = dict(_QUAD_CASES)

_YEAR_DF = pd.DataFrame({"year": [2020, 2021, 2022], "value": [1.0, 2.0, 3.0]})
_MD = SimpleNamespace(indicators={"gdp_growth": _YEAR_DF})
_BAD_MD = SimpleNamespace(indicators=[1, 2])
_EMPTY_DF = SimpleNamespace(indicators={"gdp_growth": pd.DataFrame()})
_NOCOL_DF = SimpleNamespace(indicators={"gdp_growth": pd.DataFrame({"x": [1]})})
# Zero rows but WITH the year/value columns: reaches the final `not result.empty`
# guard, which is the only place the empty fallback can return None.
_ALLNAN_DF = SimpleNamespace(
    indicators={"gdp_growth": pd.DataFrame({"year": [2020, 2021], "value": [float("nan")] * 2})}
)

_EXTRACT_CASES = (
    (_MD, "gdp_growth"),
    (None, "gdp_growth"),
    (SimpleNamespace(), "gdp_growth"),
    (_BAD_MD, "gdp_growth"),
    (_MD, "nope"),
    (_EMPTY_DF, "gdp_growth"),
    (_NOCOL_DF, "gdp_growth"),
    (_ALLNAN_DF, "gdp_growth"),
)

_EXTRACT_CONTRACT = Contract(
    name="_extract_yearly_value",
    requires=None,
    ensures=lambda args, _kwargs, result: _extract_matches(result, args),
    cases=_EXTRACT_CASES,
)


def _extract_matches(result, args) -> bool:
    if args[0] is _MD and args[1] == "gdp_growth":
        return (
            result is not None
            and result.to_dict() == {2020: 1.0, 2021: 2.0, 2022: 3.0}
            and result.index.name == "year"
        )
    return result is None


def test_the_quadrant_contract_holds():
    assert _QUAD_CONTRACT.check(_classify_quadrant) == len(_QUAD_CASES)


def test_the_quadrant_outcomes():
    for (g, i), expected in _QUAD_CASES:
        assert _classify_quadrant(g, i) == expected, (g, i)


def test_the_zero_boundary_is_high():
    # >= 0, so (0, 0) has both flags set -> reflation, not goldilocks.
    assert _classify_quadrant(0.0, 0.0) == "reflation"
    assert _classify_quadrant(0.0, -0.1) == "goldilocks"
    assert _classify_quadrant(-0.1, 0.0) == "stagflation"


def test_the_nan_inputs_are_unknown():
    assert _classify_quadrant(_NAN, 0.5) == "unknown"
    assert _classify_quadrant(0.5, _NAN) == "unknown"
    assert _classify_quadrant(_NAN, _NAN) == "unknown"


def test_the_numeric_map():
    assert QUADRANT_NUMERIC == {
        "goldilocks": 0,
        "reflation": 1,
        "stagflation": 2,
        "deflation": 3,
    }


def test_the_extract_contract_holds():
    assert _EXTRACT_CONTRACT.check(_extract_yearly_value) == len(_EXTRACT_CASES)


def test_the_extract_values():
    r = _extract_yearly_value(_MD, "gdp_growth")
    assert r.to_dict() == {2020: 1.0, 2021: 2.0, 2022: 3.0}
    assert r.index.name == "year"


def test_the_extract_none_exits():
    assert _extract_yearly_value(None, "gdp_growth") is None
    assert _extract_yearly_value(SimpleNamespace(), "gdp_growth") is None
    assert _extract_yearly_value(_BAD_MD, "gdp_growth") is None
    assert _extract_yearly_value(_MD, "nope") is None
    assert _extract_yearly_value(_EMPTY_DF, "gdp_growth") is None
    assert _extract_yearly_value(_NOCOL_DF, "gdp_growth") is None
    assert _extract_yearly_value(_ALLNAN_DF, "gdp_growth") is None


def test_the_contract_refuses_the_gt_boundary_mutation():
    def strict_gt(growth_vs_trend: float, inflation_vs_target: float) -> str:
        """Bad: uses > 0 instead of >= 0, so (0, 0) flips to deflation."""
        if math.isnan(growth_vs_trend) or math.isnan(inflation_vs_target):
            return "unknown"
        high_growth = growth_vs_trend > 0
        high_inflation = inflation_vs_target > 0
        if high_growth and not high_inflation:
            return "goldilocks"
        if high_growth and high_inflation:
            return "reflation"
        if not high_growth and high_inflation:
            return "stagflation"
        return "deflation"

    assert strict_gt(0.0, 0.0) != _classify_quadrant(0.0, 0.0)
    try:
        _QUAD_CONTRACT.check(strict_gt)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the strict > boundary.
        pass
    else:
        raise AssertionError("the clause accepted the strict > boundary")


def test_the_contract_refuses_the_empty_frame_included_mutation():
    def include_empty(macro_data, indicator_name: str):
        """Bad: returns an empty Series for a missing indicator instead of None."""
        r = _extract_yearly_value(macro_data, indicator_name)
        if r is None:
            return pd.Series(dtype=float)
        return r

    got = include_empty(_MD, "nope")
    assert got is not None and len(got) == 0
    try:
        _EXTRACT_CONTRACT.check(include_empty)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the empty Series fallback.
        pass
    else:
        raise AssertionError("the clause accepted the empty Series fallback")
