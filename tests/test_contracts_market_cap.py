"""R283: forty-ninth contract -- `company_class._market_cap` and `_price_rows`.

`_market_cap`'s docstring states the precedence and the reason:

    "Latest market cap from the cache, falling back to the profile.
     The cache is preferred because it is per-day and therefore the value the models
     actually saw; the profile is the fallback ..."

Measured rules:

| input                                               | result |
|-----------------------------------------------------|--------|
| cache `market_cap` = [1, 5, 3]                      | `3.0`  (the LAST non-null) |
| cache non-positive, profile has a positive value     | the profile value (fall through) |
| no cache, profile `market_cap`                       | the profile value |
| no cache, profile `marketCap` (camelCase)            | the profile value |
| profile value not numeric (`"abc"`)                  | `None` (skipped, not 0) |
| nothing                                              | `None` |

and `_price_rows` counts non-NaN `close` values, or 0 when there is no close column.

The discriminating case is **the precedence**: a body that read the profile first
would still answer "a positive market cap" for a case where both are set, but it
would ignore the per-day value the models actually saw.
"""

from __future__ import annotations

import pandas as pd

from operator1.company_class import _market_cap, _price_rows
from operator1.contracts import Contract, ContractViolation, checked


def _ensures_market_cap(args, _kwargs, result) -> bool:
    cache = args[0] if args else None
    profile = args[1] if len(args) > 1 else None
    if result is not None and not isinstance(result, float):
        return False
    if result is not None and not (result > 0):
        return False
    # when the cache has a positive last value, that is the answer
    if cache is not None and "market_cap" in getattr(cache, "columns", ()):
        series = cache["market_cap"].dropna()
        if len(series) and float(series.iloc[-1]) > 0:
            return result == float(series.iloc[-1])
    # otherwise, the profile's positive value (either spelling), or None
    if profile:
        for key in ("market_cap", "marketCap"):
            raw = profile.get(key)
            if raw is None:
                continue
            try:
                value = float(raw)
            except (TypeError, ValueError):
                # INTENTIONAL: this mirrors the real function -- a non-numeric
                # market_cap is skipped, not treated as 0.
                continue
            if value > 0:
                return result == value
    return result is None


MARKET_CAP_CONTRACT = Contract(
    name="_market_cap",
    requires=None,
    ensures=_ensures_market_cap,
    cases=(
        (pd.DataFrame({"market_cap": [1.0, 5.0, 3.0]}), None),
        (pd.DataFrame({"market_cap": [0.0]}), {"market_cap": 7.0}),
        (None, {"market_cap": 9.0}),
        (None, {"marketCap": 11.0}),
        (None, {"market_cap": "abc"}),
        (None, None),
    ),
)


def test_the_market_cap_contract_holds():
    assert MARKET_CAP_CONTRACT.check(_market_cap) == len(MARKET_CAP_CONTRACT.cases)


def test_the_last_cache_value_wins():
    """The value the models actually saw is the LAST one in the per-day series."""
    assert _market_cap(pd.DataFrame({"market_cap": [1.0, 5.0, 3.0]}), None) == 3.0


def test_the_cache_is_preferred_over_the_profile():
    cache = pd.DataFrame({"market_cap": [42.0]})
    assert _market_cap(cache, {"market_cap": 999.0}) == 42.0


def test_a_non_positive_cache_value_falls_through_to_the_profile():
    assert _market_cap(pd.DataFrame({"market_cap": [0.0]}), {"market_cap": 7.0}) == 7.0


def test_both_profile_spellings_are_read():
    assert _market_cap(None, {"market_cap": 9.0}) == 9.0
    assert _market_cap(None, {"marketCap": 11.0}) == 11.0


def test_a_non_numeric_profile_value_is_none_not_zero():
    assert _market_cap(None, {"market_cap": "abc"}) is None
    assert _market_cap(None, None) is None


def test_price_rows_counts_non_nan_close_values():
    assert _price_rows(pd.DataFrame({"close": [1.0, None, 3.0]})) == 2
    assert _price_rows(pd.DataFrame({"close": [1.0, 2.0, 3.0, 4.0, 5.0]})) == 5
    assert _price_rows(pd.DataFrame({"other": [1.0]})) == 0
    assert _price_rows(None) == 0


def test_the_contract_refuses_two_broken_bodies():
    def profile_first(cache, profile):
        """Reads the profile first: ignores the per-day value the models saw."""
        if profile:
            raw = profile.get("market_cap")
            if raw is not None:
                try:
                    v = float(raw)
                except (TypeError, ValueError):
                    v = None
                if v and v > 0:
                    return v
        if cache is not None and "market_cap" in getattr(cache, "columns", ()):
            series = cache["market_cap"].dropna()
            if len(series) and float(series.iloc[-1]) > 0:
                return float(series.iloc[-1])
        return None

    def zero_for_a_garbage_value(cache, profile):
        """Returns 0.0 (not None) when the profile value is not numeric."""
        got = _market_cap(cache, profile)
        return 0.0 if got is None else got

    for broken in (profile_first, zero_for_a_garbage_value):
        try:
            MARKET_CAP_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(_market_cap, MARKET_CAP_CONTRACT)
    assert wrapped(pd.DataFrame({"market_cap": [1.0, 2.0]}), None) == 2.0
    assert getattr(wrapped, "__wrapped__", None) is _market_cap
