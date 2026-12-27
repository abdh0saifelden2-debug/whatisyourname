"""R437: two-hundred-and-twenty-ninth contract -- `analysis.adaptive_windows.
get_entity_scoring_weights`, the market-specific entity-discovery scoring
weights table.

The docstring says markets with non-Latin scripts or romanization get lower
name-similarity weights and higher ticker weights to compensate. The body is a
pure table lookup: the `defaults` dict (ticker 40, name 30, country 15, sector
15, match_threshold 70), the `overrides` dict keyed by market id, and
`result.update(overrides[market_id])` only when the exact market id is present.

Measured and pinned:

* default ("" / any unknown market) -> `{'ticker_weight': 40, 'name_weight': 30,
  'country_weight': 15, 'sector_weight': 15, 'match_threshold': 70}`;
* cn_sse -> ticker 50, name 15, threshold 55 (country/sector stay 15);
* tw_mops and jp_jquants -> ticker 45, name 20, threshold 60;
* kr_dart -> ticker 42, name 25, threshold 65;
* the lookup is exact and case-sensitive: 'kr', 'us', 'CN_SSE' all fall back to
  the defaults; so does `None` (dict membership of None is False, so the
  function never raises);
* all values are int.

**Discriminating cases:** each market override (the table values), the unknown /
case-mismatch / None fallbacks, and the DEFAULT dict itself.

NOT pinned here: the rest of `adaptive_windows.py`.
"""

from __future__ import annotations

from operator1.analysis.adaptive_windows import get_entity_scoring_weights
from operator1.contracts import Contract, ContractViolation

_DEFAULTS = {
    "ticker_weight": 40,
    "name_weight": 30,
    "country_weight": 15,
    "sector_weight": 15,
    "match_threshold": 70,
}
_OVERRIDES = {
    "cn_sse": {"ticker_weight": 50, "name_weight": 15, "match_threshold": 55},
    "tw_mops": {"ticker_weight": 45, "name_weight": 20, "match_threshold": 60},
    "jp_jquants": {"ticker_weight": 45, "name_weight": 20, "match_threshold": 60},
    "kr_dart": {"ticker_weight": 42, "name_weight": 25, "match_threshold": 65},
}


def _expected(market_id: str = "") -> dict[str, int]:
    result = dict(_DEFAULTS)
    if market_id in _OVERRIDES:
        result.update(_OVERRIDES[market_id])
    return result


_CASES = (
    (),
    ("",),
    ("cn_sse",),
    ("tw_mops",),
    ("jp_jquants",),
    ("kr_dart",),
    ("kr",),
    ("us",),
    ("CN_SSE",),
    (None,),
)

SCORING_CONTRACT = Contract(
    name="get_entity_scoring_weights",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected(args[0] if args else ""),
    cases=_CASES,
)


def test_the_scoring_weights_contract_holds():
    assert SCORING_CONTRACT.check(get_entity_scoring_weights) == len(_CASES)


def test_the_default_weights_reproduce():
    got = get_entity_scoring_weights()
    assert got == _DEFAULTS
    assert get_entity_scoring_weights("") == _DEFAULTS
    assert all(isinstance(v, int) for v in got.values())


def test_the_market_overrides_reproduce():
    assert get_entity_scoring_weights("cn_sse") == {
        "ticker_weight": 50,
        "name_weight": 15,
        "country_weight": 15,
        "sector_weight": 15,
        "match_threshold": 55,
    }
    assert get_entity_scoring_weights("tw_mops")["ticker_weight"] == 45
    assert get_entity_scoring_weights("tw_mops")["name_weight"] == 20
    assert get_entity_scoring_weights("jp_jquants")["match_threshold"] == 60
    assert get_entity_scoring_weights("kr_dart")["ticker_weight"] == 42
    assert get_entity_scoring_weights("kr_dart")["name_weight"] == 25


def test_unknown_and_case_mismatched_markets_fall_back_to_defaults():
    assert get_entity_scoring_weights("kr") == _DEFAULTS
    assert get_entity_scoring_weights("us") == _DEFAULTS
    assert get_entity_scoring_weights("CN_SSE") == _DEFAULTS
    # None is not in the overrides dict -> defaults, no exception.
    assert get_entity_scoring_weights(None) == _DEFAULTS


def test_the_contract_refuses_the_wrong_default_mutation():
    def wrong_default(market_id: str = ""):
        """Bad: the default name_weight is 40, not 30 (swapped with ticker)."""
        defaults = {
            "ticker_weight": 40,
            "name_weight": 40,
            "country_weight": 15,
            "sector_weight": 15,
            "match_threshold": 70,
        }
        result = dict(defaults)
        if market_id in _OVERRIDES:
            result.update(_OVERRIDES[market_id])
        return result

    assert wrong_default() != get_entity_scoring_weights()
    try:
        SCORING_CONTRACT.check(wrong_default)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body with a wrong default.
        pass
    else:
        raise AssertionError("the clause accepted a wrong default table")


def test_the_contract_refuses_the_case_insensitive_mutation():
    def case_insensitive(market_id: str = ""):
        """Bad: lowercases the input so any casing matches the override."""
        result = dict(_DEFAULTS)
        key = market_id.lower() if isinstance(market_id, str) else market_id
        if key in _OVERRIDES:
            result.update(_OVERRIDES[key])
        return result

    assert case_insensitive("CN_SSE") != get_entity_scoring_weights("CN_SSE")
    try:
        SCORING_CONTRACT.check(case_insensitive)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a case-insensitive lookup.
        pass
    else:
        raise AssertionError("the clause accepted a case-insensitive lookup")
