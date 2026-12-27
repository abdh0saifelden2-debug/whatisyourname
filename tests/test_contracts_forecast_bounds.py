"""R324: eighty-ninth contract -- `bound_survival_forecast`, the one-sided survival-mode
forecast caps that prevent an optimistic forecast in a crisis.

The docstring states the purpose: "From stress testing practice: in survival mode, apply
conservative bounds to prevent unrealistic optimistic forecasts." The five rules are
stated at their sites:

* "Revenue can't grow in survival mode -- cap at last actual" -> `min(forecast, last)`;
* "Cash can only decline at most by the max observed burn rate" -> `max(forecast,
  last + min(ocf))`;
* "Debt doesn't decrease in crisis (no refinancing available)" -> `max(forecast, last)`;
* "Gross margin can't improve during crisis -- cap at last actual" -> `min(...)`;
* "Current ratio can't improve without new equity/refinancing" -> `min(...)`.

Measured across all four regimes on a cache with revenue 100, cash 50, OCF -10, debt 200,
gross margin 0.4, current ratio 1.2: **`normal` returns every forecast untouched**
(150 -> 150, 0 -> 0, 100 -> 100, 0.9 -> 0.9, 5 -> 5); every survival regime caps revenue
at 100, floors cash at 40 (`50 + (-10)`), floors debt at 200, caps the margin at 0.4 and
the current ratio at 1.2. A **variable with no rule is returned unchanged** (999), a
missing column or an all-NaN column is returned unchanged, and `bound_forecast_dict`
passes a `normal` dict through unchanged while bounding a survival dict and leaving a
non-numeric value alone.

The discriminating case is **direction**: the revenue rule is a cap (`min`) and the debt
rule is a floor (`max`). A body that used the same direction for both would still
"bound" the forecast, and would let a crisis forecast grow revenue or shrink debt -- the
two things the rules exist to stop. The clause pins both directions.

NOT pinned here: the regime table `_MODEL_CONFIGS` and the `MODEL_CONFIG_CONSUMERS`
claim (ledger R155 already records that eight of the nine fields have no consumer).
"""

from __future__ import annotations

import pandas as pd

from operator1.analysis.survival_regime_controller import (
    bound_forecast_dict,
    bound_survival_forecast,
)
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=3, freq="D")
_SURVIVAL = ("company_survival", "modified_survival", "extreme_survival")


def _cache() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "revenue": [100.0] * 3,
            "cash_and_equivalents": [50.0] * 3,
            "operating_cash_flow": [-10.0] * 3,
            "total_debt": [200.0] * 3,
            "gross_margin": [0.4] * 3,
            "current_ratio": [1.2] * 3,
        },
        index=_INDEX,
    )


def _last(cache: pd.DataFrame, column: str) -> float:
    return float(cache[column].dropna().iloc[-1])


def _ensures_bound(args, _kwargs, result) -> bool:
    variable = args[0]
    forecast = args[1]
    cache = args[2]
    regime = args[3]
    if not isinstance(result, float):
        return False
    # `normal` (and any non-survival regime) is the identity
    if regime not in _SURVIVAL:
        return result == forecast
    if variable not in cache.columns or cache[variable].dropna().empty:
        return result == forecast
    last = _last(cache, variable)
    # THE RULE: the direction is one-sided and per variable. `min` caps what must not
    # improve; `max` floors what must not improve in the other direction.
    if variable == "revenue":
        return result == min(forecast, last)
    if variable in ("total_debt", "short_term_debt", "long_term_debt"):
        return result == max(forecast, last)
    if variable in ("gross_margin", "operating_margin", "net_margin", "current_ratio"):
        return result == min(forecast, last)
    if variable == "cash_and_equivalents" and "operating_cash_flow" in cache.columns:
        ocf = cache["operating_cash_flow"].dropna()
        if not ocf.empty:
            return result == max(forecast, last + float(ocf.min()))
    return result == forecast


_BOUND_CASES = tuple(
    (var, value, _cache(), regime)
    for regime in (*_SURVIVAL, "normal")
    for var, value in (
        ("revenue", 150.0),
        ("cash_and_equivalents", 0.0),
        ("total_debt", 100.0),
        ("gross_margin", 0.9),
        ("current_ratio", 5.0),
        ("close", 999.0),
    )
)

BOUND_CONTRACT = Contract(
    name="bound_survival_forecast",
    requires=None,
    ensures=_ensures_bound,
    cases=_BOUND_CASES,
)


def test_the_bound_contract_holds():
    assert BOUND_CONTRACT.check(bound_survival_forecast) == len(_BOUND_CASES)


def test_normal_leaves_every_forecast_untouched():
    cache = _cache()
    for var, value in (
        ("revenue", 150.0),
        ("cash_and_equivalents", 0.0),
        ("total_debt", 100.0),
        ("gross_margin", 0.9),
        ("current_ratio", 5.0),
    ):
        assert bound_survival_forecast(var, value, cache, "normal") == value, var


def test_every_survival_regime_applies_the_same_five_bounds():
    cache = _cache()
    for regime in _SURVIVAL:
        assert bound_survival_forecast("revenue", 150.0, cache, regime) == 100.0, regime
        assert bound_survival_forecast("cash_and_equivalents", 0.0, cache, regime) == 40.0, regime
        assert bound_survival_forecast("total_debt", 100.0, cache, regime) == 200.0, regime
        assert bound_survival_forecast("gross_margin", 0.9, cache, regime) == 0.4, regime
        assert bound_survival_forecast("current_ratio", 5.0, cache, regime) == 1.2, regime


def test_the_directions_are_opposite_for_revenue_and_debt():
    """The discriminating rule: revenue is capped (`min`), debt is floored (`max`)."""
    cache = _cache()
    # a LOWER revenue forecast is allowed through (the cap only limits the upside)
    assert bound_survival_forecast("revenue", 60.0, cache, "company_survival") == 60.0
    # a HIGHER debt forecast is allowed through (the floor only limits the downside)
    assert bound_survival_forecast("total_debt", 300.0, cache, "company_survival") == 300.0


def test_an_unknown_or_missing_variable_is_returned_unchanged():
    cache = _cache()
    assert bound_survival_forecast("close", 999.0, cache, "company_survival") == 999.0
    assert bound_survival_forecast("not_a_column", 999.0, cache, "company_survival") == 999.0
    all_nan = pd.DataFrame({"revenue": [float("nan")] * 3}, index=_INDEX)
    assert bound_survival_forecast("revenue", 150.0, all_nan, "company_survival") == 150.0


def test_the_dict_wrapper_bounds_survival_and_passes_normal_through():
    cache = _cache()
    assert bound_forecast_dict({"revenue": {"1d": 150.0}}, cache, "normal") == {
        "revenue": {"1d": 150.0}
    }
    assert bound_forecast_dict({"revenue": {"1d": 150.0}}, cache, "company_survival") == {
        "revenue": {"1d": 100.0}
    }
    # a non-numeric value is passed through rather than raising
    assert bound_forecast_dict({"revenue": {"1d": "bad"}}, cache, "company_survival") == {
        "revenue": {"1d": "bad"}
    }
    assert bound_forecast_dict({"revenue": 5.0}, cache, "company_survival") == {"revenue": 5.0}


def test_the_contract_refuses_a_body_that_floors_revenue_and_caps_debt():
    def wrong_direction(variable: str, forecast: float, cache: pd.DataFrame, regime: str) -> float:
        """Both rules use `max`: a crisis forecast may grow revenue and shrink debt."""
        if regime not in _SURVIVAL:
            return forecast
        if variable not in cache.columns or cache[variable].dropna().empty:
            return forecast
        last = _last(cache, variable)
        if variable in ("revenue", "total_debt", "gross_margin", "current_ratio"):
            return max(forecast, last)
        return bound_survival_forecast(variable, forecast, cache, regime)

    cache = _cache()
    try:
        BOUND_CONTRACT.check(wrong_direction)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the inverted directions.
        pass
    else:
        raise AssertionError("the clause accepted a body that floors revenue")
    # the rule stated directly: the real function caps revenue at the last actual
    assert not _ensures_bound(
        ("revenue", 150.0, cache, "company_survival"),
        {},
        wrong_direction("revenue", 150.0, cache, "company_survival"),
    ), "the clause accepted a floored revenue forecast"
