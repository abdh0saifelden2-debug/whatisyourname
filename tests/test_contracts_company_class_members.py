"""R305: seventieth contract -- `CompanyClass.uses_proxies` and `describe`.

Two members with a stated rule:

* `uses_proxies`: "True when the pipeline should fall back to statement-derived proxies.
  This is what `is_private_company` was really being asked. Naming it separately means the
  call site can keep its meaning while the confusing name goes away." Measured: it is
  exactly `pricing is Pricing.UNPRICED` -- independent of disclosure, size and whale.
* `describe()`: "One line for a log or a profile section." Measured: it carries the three
  axis values joined by `/`, the cap as `$<x>B` when known or `cap unknown`, the
  `[whale]` tag only when `is_whale`, and the reason after ` -- `.

The discriminating case is `uses_proxies`' independence from `disclosure`: a body returning
`disclosure is UNKNOWN` would look right on the private-company case and be wrong whenever
a listed company has no price data.

Note: this class was in `company_class.py`; the module had no contract on the dataclass's
own members yet (R255/R266/R283 covered the functions).
"""

from __future__ import annotations

from operator1.company_class import CompanyClass, Disclosure, Pricing, SizeTier
from operator1.contracts import Contract, ContractViolation, checked


def _cls(**kw) -> CompanyClass:
    base = {
        "disclosure": Disclosure.LISTED,
        "pricing": Pricing.PRICED,
        "size": SizeTier.LARGE,
        "is_whale": False,
        "reason": "why",
    }
    base.update(kw)
    return CompanyClass(**base)


def _obj(args, kwargs):
    """Find the CompanyClass by TYPE: `check(Class.method)` passes (self,), while
    `checked(bound_method)` passes no self at all (measured IndexError on args[0])."""
    for a in (*args, *kwargs.values()):
        if isinstance(a, CompanyClass):
            return a
    return None


def _ensures_proxies(args, kwargs, result) -> bool:
    obj = _obj(args, kwargs)
    if obj is None:
        return False
    return result is (obj.pricing is Pricing.UNPRICED)


PROXIES_CONTRACT = Contract(
    name="uses_proxies",
    requires=None,
    ensures=_ensures_proxies,
    cases=(
        (_cls(pricing=Pricing.UNPRICED),),
        (_cls(pricing=Pricing.PRICED),),
    ),
)


def _ensures_describe(args, kwargs, result) -> bool:
    obj = _obj(args, kwargs)
    if obj is None or not isinstance(result, str):
        return False
    # the three axes appear joined by '/'
    if f"{obj.disclosure.value}/{obj.pricing.value}/{obj.size.value}" not in result:
        return False
    # the cap is formatted when known, else the literal
    if obj.market_cap:
        if f"${obj.market_cap / 1e9:.1f}B" not in result:
            return False
    elif "cap unknown" not in result:
        return False
    # the whale tag only when is_whale
    if obj.is_whale and "[whale]" not in result:
        return False
    if not obj.is_whale and "[whale]" in result:
        return False
    return obj.reason in result


DESCRIBE_CONTRACT = Contract(
    name="describe",
    requires=None,
    ensures=_ensures_describe,
    cases=(
        (_cls(market_cap=3e11, is_whale=True, size=SizeTier.WHALE),),
        (_cls(pricing=Pricing.UNPRICED, disclosure=Disclosure.UNKNOWN, size=SizeTier.UNKNOWN),),
    ),
)


def test_the_proxies_contract_holds():
    # `uses_proxies` is a PROPERTY: its getter is the callable the clause checks
    assert PROXIES_CONTRACT.check(CompanyClass.uses_proxies.fget) == len(PROXIES_CONTRACT.cases)


def test_the_describe_contract_holds():
    assert DESCRIBE_CONTRACT.check(CompanyClass.describe) == len(DESCRIBE_CONTRACT.cases)


def test_uses_proxies_is_the_unpriced_axis():
    assert _cls(pricing=Pricing.PRICED).uses_proxies is False
    assert _cls(pricing=Pricing.UNPRICED).uses_proxies is True


def test_uses_proxies_does_not_depend_on_disclosure():
    """The discriminating case: a LISTED company with no price data still uses proxies."""
    assert _cls(disclosure=Disclosure.LISTED, pricing=Pricing.UNPRICED).uses_proxies is True
    assert _cls(disclosure=Disclosure.UNKNOWN, pricing=Pricing.PRICED).uses_proxies is False


def test_describe_joins_the_three_axes():
    text = _cls().describe()
    assert "listed/priced/large" in text, text


def test_describe_shows_the_cap_or_the_unknown_literal():
    assert "$300.0B" in _cls(market_cap=3e11).describe()
    assert "cap unknown" in _cls().describe()


def test_describe_shows_the_whale_tag_only_when_is_whale():
    assert "[whale]" in _cls(is_whale=True, size=SizeTier.WHALE).describe()
    assert "[whale]" not in _cls(is_whale=False).describe()


def test_describe_ends_with_the_reason():
    text = _cls(reason="a stated basis").describe()
    assert text.endswith("a stated basis"), text


def test_the_contract_refuses_two_broken_bodies():
    def proxies_from_disclosure(obj: CompanyClass) -> bool:
        """`disclosure is UNKNOWN`: right on the private case, wrong for a listed no-price co."""
        return obj.disclosure is Disclosure.UNKNOWN

    def describe_drops_the_reason(obj: CompanyClass) -> str:
        """Leaves out the basis: the whole point of the field."""
        return f"{obj.disclosure.value}/{obj.pricing.value}/{obj.size.value}"

    for broken in (proxies_from_disclosure, describe_drops_the_reason):
        try:
            PROXIES_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_clause_holds_for_the_bound_method_by_hand():
    """`checked(bound_method)` passes NO self, so the clause cannot find the object
    (measured: ContractViolation). The unbound form keeps `self` in the args, which is
    what the clause checks -- exercised here by hand.
    """
    obj = _cls(pricing=Pricing.UNPRICED)
    assert DESCRIBE_CONTRACT.ensures((obj,), {}, obj.describe())
    assert "cap unknown" in obj.describe()
    # the unbound method through `checked` still carries self
    wrapped = checked(CompanyClass.describe, DESCRIBE_CONTRACT)
    assert "cap unknown" in wrapped(obj)
    assert getattr(wrapped, "__wrapped__", None) is CompanyClass.describe
