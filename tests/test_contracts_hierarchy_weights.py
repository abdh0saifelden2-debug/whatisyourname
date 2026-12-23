"""R259: twenty-fifth contract -- `scoring_weights.get_hierarchy_weights`, the tier weights.

Four survival regimes, each a five-number tier vector. Two properties a consumer depends
on and nobody had written down:

* **each regime's weights sum to 100** -- they are percentages across five tiers, so a
  regime whose vector sums to 99 or 101 reweights the whole hierarchy silently;
* **an unknown regime falls back to the `normal` vector**, not to an empty list or an
  exception (measured: `get_hierarchy_weights("unknown_regime") == [20,20,20,20,20]`).

Plus the four documented vectors themselves, so a config edit that changes a regime's
shape is visible.

MEASURED while falsifying: the four vectors live in `config/scoring_weights.yml` (all
four regimes present), which overrides the `defaults` dict inside the function -- so the
in-code vectors are a DORMANT FALLBACK, not the live value. Editing the code default
changed nothing (the clause still passed); editing the CONFIG made 4 tests fail. That is
worth knowing before anyone "fixes" a regime weight in the Python file.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation, checked
from operator1.scoring_weights import get_hierarchy_weights

#: The four documented regimes and their default vectors (from the function's `defaults`).
_REGIMES: dict[str, list[int]] = {
    "normal": [20, 20, 20, 20, 20],
    "company_survival": [50, 30, 15, 4, 1],
    "modified_survival": [40, 35, 20, 4, 1],
    "extreme_survival": [60, 30, 10, 0, 0],
}
_UNKNOWN = ("unknown_regime", "", "NORMAL", "Normal")


def _ensures_hierarchy(args, _kwargs, result) -> bool:
    regime = args[0] if args else ""
    if not isinstance(result, list):
        return False
    if not all(isinstance(x, int | float) for x in result):
        return False
    # 1. five tiers, and they sum to 100 (they are percentages)
    if len(result) != 5:
        return False
    if abs(sum(result) - 100) > 1e-9:
        return False
    # 2. an unknown regime gets the normal vector
    if regime not in _REGIMES:
        return result == get_hierarchy_weights("normal")
    return True


HIERARCHY_CONTRACT = Contract(
    name="get_hierarchy_weights",
    requires=None,
    ensures=_ensures_hierarchy,
    cases=tuple((r,) for r in (*_REGIMES, *_UNKNOWN)),
)


def test_the_hierarchy_contract_holds():
    n = HIERARCHY_CONTRACT.check(get_hierarchy_weights)
    assert n == len(HIERARCHY_CONTRACT.cases), f"only {n} cases were in contract"


def test_every_regime_vector_sums_to_one_hundred():
    """A vector summing to 99 or 101 reweights the whole hierarchy silently."""
    for regime in _REGIMES:
        got = get_hierarchy_weights(regime)
        assert sum(got) == 100, f"{regime}: {got} sums to {sum(got)}"
        assert len(got) == 5, f"{regime}: {len(got)} tiers"


def test_the_default_vectors_are_the_documented_ones():
    """If the config changes one of these, the contract test says so."""
    for regime, expected in _REGIMES.items():
        assert get_hierarchy_weights(regime) == expected, regime


def test_an_unknown_regime_falls_back_to_normal():
    for regime in _UNKNOWN:
        assert get_hierarchy_weights(regime) == get_hierarchy_weights("normal"), repr(regime)


def test_the_contract_refuses_two_broken_bodies():
    def sums_to_ninety_nine(regime):
        """A vector one short of 100: the hierarchy is silently mis-weighted."""
        return [20, 20, 20, 20, 19]

    def unknown_regime_returns_empty(regime):
        """An unknown regime gets no weights at all, rather than the normal vector."""
        return get_hierarchy_weights(regime) if regime in _REGIMES else []

    for broken in (sums_to_ninety_nine, unknown_regime_returns_empty):
        try:
            HIERARCHY_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(get_hierarchy_weights, HIERARCHY_CONTRACT)
    assert wrapped("company_survival") == [50, 30, 15, 4, 1]
    assert getattr(wrapped, "__wrapped__", None) is get_hierarchy_weights
