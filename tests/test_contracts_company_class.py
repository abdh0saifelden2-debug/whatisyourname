"""R255: twenty-first contract -- `company_class.size_tier_for`, the size boundary rule.

The docstring states the rule and one deliberate choice:

    "Classify *market_cap* (USD) into a :class:`SizeTier`.
     Returns ``UNKNOWN`` for a missing or non-positive cap rather than guessing a tier:
     an absent market cap usually means the price source failed, and assigning it
     ``micro`` would make a fetch failure look like a small company."

So the clause has three parts:

1. **Boundaries are inclusive and ordered** -- `cap >= bound` against
   `_SIZE_BOUNDS = (200e9 WHALE, 10e9 LARGE, 2e9 MID, 300e6 SMALL, 0.0 MICRO)`, so
   exactly 200e9 is WHALE and one cent below it is LARGE.
2. **Missing or non-positive is UNKNOWN**, never MICRO. This is the discriminating
   half: a body that dropped the `cap > 0` guard would classify a failed fetch as a
   micro-cap and nothing else in the pipeline would notice.
3. The answer is always one of the five `SizeTier` values, and the tier never *falls*
   as the cap rises (monotone).
"""

from __future__ import annotations

from operator1.company_class import _SIZE_BOUNDS, SizeTier, size_tier_for
from operator1.contracts import Contract, ContractViolation, checked

#: (market_cap, expected tier). The expected side IS the rule.
_CASES: tuple[tuple[object, SizeTier], ...] = (
    (None, SizeTier.UNKNOWN),
    (0, SizeTier.UNKNOWN),
    (0.0, SizeTier.UNKNOWN),
    (-1, SizeTier.UNKNOWN),
    (-1e12, SizeTier.UNKNOWN),
    (1e6, SizeTier.MICRO),
    (1e-9, SizeTier.MICRO),
    (299_999_999.0, SizeTier.MICRO),
    (300e6, SizeTier.SMALL),
    (2e9 - 1, SizeTier.SMALL),
    (2e9, SizeTier.MID),
    (10e9 - 1, SizeTier.MID),
    (10e9, SizeTier.LARGE),
    (200e9 - 1, SizeTier.LARGE),
    (200e9, SizeTier.WHALE),
    (1e15, SizeTier.WHALE),
    ("1000000", SizeTier.MICRO),  # a string cap is coerced
    ("not a number", SizeTier.UNKNOWN),
)


def _ensures_size_tier(args, _kwargs, result) -> bool:
    cap = args[0]
    if not isinstance(result, SizeTier):
        return False
    # 1. missing or non-positive -> UNKNOWN, never a tier
    try:
        numeric = float(cap) if cap is not None else None
    except (TypeError, ValueError):
        numeric = None
    if numeric is None or not (numeric > 0):
        return result is SizeTier.UNKNOWN
    # 2. otherwise the first bound the cap clears decides the tier
    for bound, tier in _SIZE_BOUNDS:
        if numeric >= bound:
            return result is tier
    return result is SizeTier.UNKNOWN


SIZE_TIER_CONTRACT = Contract(
    name="size_tier_for",
    requires=None,
    ensures=_ensures_size_tier,
    cases=tuple((cap,) for cap, _e in _CASES),
)


def test_the_size_tier_contract_holds():
    n = SIZE_TIER_CONTRACT.check(size_tier_for)
    assert n == len(_CASES), f"only {n} of {len(_CASES)} cases were in contract"


def test_the_expected_side_of_every_case_is_satisfied():
    for cap, expected in _CASES:
        assert size_tier_for(cap) is expected, f"{cap!r} -> {size_tier_for(cap)!r}"


def test_a_missing_or_non_positive_cap_is_unknown_never_micro():
    """The docstring's deliberate choice: a failed fetch must not look like a small cap."""
    for bad in (None, 0, 0.0, -1, -1e12):
        got = size_tier_for(bad)
        assert got is SizeTier.UNKNOWN, f"{bad!r} -> {got!r}"
        assert got is not SizeTier.MICRO


def test_the_boundaries_are_inclusive():
    """`cap >= bound`: exactly the bound belongs to the tier ABOVE it."""
    for bound, tier in _SIZE_BOUNDS:
        if bound == 0.0:
            continue  # MICRO's bound is the floor, covered by the positive tests
        assert size_tier_for(bound) is tier, f"{bound} should be {tier}"
        assert size_tier_for(bound - 1) is not tier, f"{bound - 1} should not be {tier}"


def test_the_tier_never_falls_as_the_cap_rises():
    """Monotone in the cap: a bigger company is never in a smaller tier."""
    order = [
        SizeTier.MICRO,
        SizeTier.SMALL,
        SizeTier.MID,
        SizeTier.LARGE,
        SizeTier.WHALE,
    ]
    caps = [1e6, 300e6, 2e9, 10e9, 200e9, 1e15]
    tiers = [size_tier_for(c) for c in caps]
    ranks = [order.index(t) for t in tiers]
    assert ranks == sorted(ranks), list(zip(caps, tiers, strict=True))


def test_the_contract_refuses_two_broken_bodies():
    def classifies_missing_as_micro(cap):
        """The defect the docstring warns about: a failed fetch looks like a micro-cap."""
        if cap is None:
            return SizeTier.MICRO
        return size_tier_for(cap)

    def off_by_one_boundary(cap):
        """`cap > bound` instead of `>=`: exactly 200e9 falls to LARGE."""
        try:
            numeric = float(cap)
        except (TypeError, ValueError):
            return SizeTier.UNKNOWN
        if not (numeric > 0):
            return SizeTier.UNKNOWN
        for bound, tier in _SIZE_BOUNDS:
            if numeric > bound:
                return tier
        return SizeTier.UNKNOWN

    assert classifies_missing_as_micro(None) is SizeTier.MICRO, "must reproduce the defect"
    assert off_by_one_boundary(200e9) is SizeTier.LARGE, "must reproduce the defect"
    for broken in (classifies_missing_as_micro, off_by_one_boundary):
        try:
            SIZE_TIER_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(size_tier_for, SIZE_TIER_CONTRACT)
    assert wrapped(200e9) is SizeTier.WHALE
    assert wrapped(None) is SizeTier.UNKNOWN
    assert getattr(wrapped, "__wrapped__", None) is size_tier_for
