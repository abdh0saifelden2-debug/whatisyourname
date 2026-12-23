"""R266: thirty-second contract -- `company_class.classify_company`, the three axes.

The class docstring names the three axes and the `reason` requirement:

    "``Disclosure``  does the company file financial statements?  (listed / private)
     ``Pricing``     do we actually hold price data for it?      (priced / unpriced)
     ``reason`` is required rather than optional. Every silent-classification defect in
     this repo ... was invisible because [the reason was absent]."

Measured rules the clause pins:

* **`pricing`** is PRICED when the cache holds at least `_MIN_PRICE_ROWS` (5) close
  values, else UNPRICED;
* **`disclosure`**: a profile declaring `private`/`unlisted` wins; else PRICED implies
  LISTED; else UNKNOWN -- with the reason saying which basis was used;
* **`is_whale` is `size is WHALE AND the peer set is international`** -- the docstring
  spells this out: "is_whale is true when the company clears the cap threshold **and**
  any peer sits in a different market". A whale with no foreign peer is NOT `is_whale`;
* **`reason` is non-empty** and names the basis.

The discriminating case is the whale-without-international-peers: a body that set
`is_whale = size is WHALE` would pass every "big company" case.
"""

from __future__ import annotations

import pandas as pd

import operator1.company_class as cc
from operator1.company_class import (
    Disclosure,
    Pricing,
    SizeTier,
    classify_company,
)
from operator1.contracts import Contract, checked


def _priced_cache(cap: float = 3e11) -> pd.DataFrame:
    n = cc._MIN_PRICE_ROWS
    return pd.DataFrame({"close": [1.0] * n, "market_cap": [cap] * n})


def _ensures_classify(args, kwargs, result) -> bool:
    cache = args[0] if args else kwargs.get("cache")
    profile = kwargs.get("profile")
    market_id = kwargs.get("market_id", "")
    peer_markets = kwargs.get("peer_markets", ())
    if not isinstance(result, cc.CompanyClass):
        return False
    # 1. reason is required and non-empty
    if not result.reason:
        return False
    # 2. pricing follows the row count
    rows = cc._price_rows(cache)
    expected_pricing = Pricing.PRICED if rows >= cc._MIN_PRICE_ROWS else Pricing.UNPRICED
    if result.pricing is not expected_pricing:
        return False
    # 3. is_whale is size WHALE AND a peer in another market
    other = {m for m in peer_markets if m and m != market_id}
    expected_whale = result.size is SizeTier.WHALE and bool(other)
    if result.is_whale is not expected_whale:
        return False
    # 4. a declared private profile wins over the pricing inference
    declared = ""
    if profile:
        declared = str(profile.get("disclosure", "") or profile.get("company_type", "")).lower()
    if declared in {"private", "unlisted"}:
        return result.disclosure is Disclosure.PRIVATE
    if result.pricing is Pricing.PRICED:
        return result.disclosure is Disclosure.LISTED
    return result.disclosure is Disclosure.UNKNOWN


CLASSIFY_CONTRACT = Contract(
    name="classify_company",
    requires=None,
    ensures=_ensures_classify,
    cases=(
        (None,),
        (_priced_cache(),),
    ),
)


def test_the_classify_contract_holds_for_the_bare_cases():
    assert CLASSIFY_CONTRACT.check(classify_company) == len(CLASSIFY_CONTRACT.cases)


def test_the_contract_holds_with_keyword_arguments():
    """The keyword forms the callers use (market_id, peer_markets, profile)."""
    priced = _priced_cache()
    cases = [
        (priced, {"market_id": "us_sec_edgar", "peer_markets": ("jp_tse",)}),
        (priced, {"market_id": "us_sec_edgar", "peer_markets": ()}),
        (priced, {"profile": {"disclosure": "private"}}),
        (None, {"profile": {"disclosure": "unlisted"}}),
        (None, {}),
    ]
    for cache, kwargs in cases:
        got = classify_company(cache, **kwargs)
        assert CLASSIFY_CONTRACT.ensures((cache,), kwargs, got), (cache is None, kwargs)


def test_pricing_follows_the_minimum_row_count():
    assert cc._MIN_PRICE_ROWS == 5
    assert classify_company(_priced_cache()).pricing is Pricing.PRICED
    short = pd.DataFrame({"close": [1.0] * 4, "market_cap": [3e11] * 4})
    assert classify_company(short).pricing is Pricing.UNPRICED
    assert classify_company(None).pricing is Pricing.UNPRICED


def test_a_whale_needs_a_foreign_peer_to_be_is_whale():
    """The international condition the registry's `market:` field was carrying."""
    priced = _priced_cache()
    whale_intl = classify_company(priced, market_id="us_sec_edgar", peer_markets=("jp_tse",))
    assert whale_intl.size is SizeTier.WHALE
    assert whale_intl.is_whale is True
    assert "international" in whale_intl.reason

    whale_domestic = classify_company(priced, market_id="us_sec_edgar", peer_markets=())
    assert whale_domestic.size is SizeTier.WHALE
    assert whale_domestic.is_whale is False, "a domestic whale is not is_whale"
    assert "not international" in whale_domestic.reason

    # a peer in the SAME market is not international either
    same = classify_company(priced, market_id="us_sec_edgar", peer_markets=("us_sec_edgar",))
    assert same.is_whale is False


def test_a_declared_private_profile_wins_over_the_pricing_inference():
    priced = _priced_cache()
    got = classify_company(priced, profile={"disclosure": "private"})
    assert got.disclosure is Disclosure.PRIVATE
    assert "declared in the profile" in got.reason
    got2 = classify_company(priced, profile={"company_type": "unlisted"})
    assert got2.disclosure is Disclosure.PRIVATE


def test_priced_implies_listed_and_unpriced_implies_unknown():
    assert classify_company(_priced_cache()).disclosure is Disclosure.LISTED
    bare = classify_company(None)
    assert bare.disclosure is Disclosure.UNKNOWN
    assert "could be private, delisted, or a failed fetch" in bare.reason


def test_the_reason_always_names_its_basis():
    for cache, kwargs in (
        (_priced_cache(), {"market_id": "us_sec_edgar", "peer_markets": ("jp_tse",)}),
        (_priced_cache(), {}),
        (None, {}),
        (None, {"profile": {"disclosure": "private"}}),
    ):
        got = classify_company(cache, **kwargs)
        assert got.reason and ";" in got.reason, got.reason


def test_the_contract_refuses_two_broken_bodies():
    def whale_ignores_international(cache=None, **kwargs):
        """The defect: `is_whale = size is WHALE`, dropping the international condition."""
        real = classify_company(cache, **kwargs)
        return cc.CompanyClass(
            disclosure=real.disclosure,
            pricing=real.pricing,
            size=real.size,
            is_whale=real.size is SizeTier.WHALE,  # the defect
            reason=real.reason,
            market_id=real.market_id,
            market_cap=real.market_cap,
        )

    def no_reason(cache=None, **kwargs):
        """An empty reason: the class docstring says it is required."""
        real = classify_company(cache, **kwargs)
        return cc.CompanyClass(
            disclosure=real.disclosure,
            pricing=real.pricing,
            size=real.size,
            is_whale=real.is_whale,
            reason="",
            market_id=real.market_id,
            market_cap=real.market_cap,
        )

    priced = _priced_cache()
    domestic = whale_ignores_international(priced, market_id="us_sec_edgar", peer_markets=())
    assert domestic.is_whale is True, "the broken body must claim a domestic whale is is_whale"
    assert (
        CLASSIFY_CONTRACT.ensures(
            (priced,), {"market_id": "us_sec_edgar", "peer_markets": ()}, domestic
        )
        is False
    )

    blank = no_reason(priced)
    assert blank.reason == ""
    assert CLASSIFY_CONTRACT.ensures((priced,), {}, blank) is False


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(classify_company, CLASSIFY_CONTRACT)
    got = wrapped(None)
    assert got.pricing is Pricing.UNPRICED
    assert getattr(wrapped, "__wrapped__", None) is classify_company
