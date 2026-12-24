"""R314: seventy-ninth contract -- `_economic_significance` and `_sector_membership`.

Two more membership functions from `analysis/fuzzy_protection`, and both carry a rule the
code comments make explicit:

* `_economic_significance(market_cap, gdp)` -- "Fuzzy membership for market_cap / GDP
  ratio." The comment records **ledger R157**: the shape is **two piecewise-linear ramps,
  NOT a sigmoid** (the comment used to say sigmoid; measured, it takes 0.0 at 0.0001,
  0.1778 at 0.0005, 0.4 at 0.001, 0.55 at 0.002, 1.0 from 0.005 up, while a sigmoid with
  center 0.001 / steepness 10 gives ~0.5 everywhere). Measured and pinned here: the
  anchors, the 1.0 plateau from 0.005, 0.0 below 0.0001, and 0.0 when either input is
  None or gdp <= 0.
* `_sector_membership(sector)` -- "Return fuzzy membership for sector strategicness."
  Measured: an exact match returns the table score; a **partial** match (key in sector or
  sector in key) returns the table score; None/unknown returns **0.1** (low protection).

The discriminating case is the **linear-vs-sigmoid** shape: a sigmoid body would satisfy
"returns a float in [0,1] monotone" and be ~0.5 everywhere the ramps are 0.18-0.55 --
the R157 defect, pinned here so it cannot come back.

Note: the sector table is a module dict (data); this contract checks the LOOKUP rule, not
the individual scores.
"""

from __future__ import annotations

from operator1.analysis.fuzzy_protection import (
    _SECTOR_SCORES,
    _economic_significance,
    _sector_membership,
)
from operator1.contracts import Contract, ContractViolation, checked

_RATIOS = (0.0, 0.00005, 0.0001, 0.0005, 0.001, 0.002, 0.005, 0.01, 1.0)


def _ensures_econ(args, _kwargs, result) -> bool:
    cap, gdp = args[0], args[1]
    if not isinstance(result, float) or not (0.0 <= result <= 1.0):
        return False
    if cap is None or gdp is None or gdp <= 0:
        return result == 0.0
    ratio = cap / gdp
    if ratio >= 0.005:
        return result == 1.0
    if ratio >= 0.001:
        return abs(result - (0.4 + 0.6 * (ratio - 0.001) / (0.005 - 0.001))) < 1e-12
    if ratio >= 0.0001:
        return abs(result - (0.4 * (ratio - 0.0001) / (0.001 - 0.0001))) < 1e-12
    return result == 0.0


ECON_CONTRACT = Contract(
    name="_economic_significance",
    requires=None,
    ensures=_ensures_econ,
    cases=(*tuple((r, 1.0) for r in _RATIOS), (None, 1.0), (1.0, 0.0), (1.0, None)),
)


def _ensures_sector(args, _kwargs, result) -> bool:
    sector = args[0]
    if not isinstance(result, float):
        return False
    if not sector:
        return result == 0.1
    s = sector.lower().strip()
    if s in _SECTOR_SCORES:
        return result == _SECTOR_SCORES[s]
    for key, score in _SECTOR_SCORES.items():
        if key in s or s in key:
            return result == score
    return result == 0.1


SECTOR_CONTRACT = Contract(
    name="_sector_membership",
    requires=None,
    ensures=_ensures_sector,
    cases=(
        (None,),
        ("",),
        ("zzz_not_a_sector",),
        ("Energy",),
        ("defense",),
        ("oil & gas",),
    ),
)


def test_the_econ_contract_holds():
    assert ECON_CONTRACT.check(_economic_significance) == len(ECON_CONTRACT.cases)


def test_the_sector_contract_holds():
    assert SECTOR_CONTRACT.check(_sector_membership) == len(SECTOR_CONTRACT.cases)


def test_the_economic_ramps_hit_their_anchors():
    """The R157 measured anchors -- a sigmoid body cannot produce these."""
    assert _economic_significance(0.0001, 1.0) == 0.0
    assert abs(_economic_significance(0.0005, 1.0) - 0.1778) < 1e-4
    assert abs(_economic_significance(0.001, 1.0) - 0.4) < 1e-12
    assert abs(_economic_significance(0.002, 1.0) - 0.55) < 1e-12
    assert _economic_significance(0.005, 1.0) == 1.0


def test_the_economic_plateau_and_floor():
    assert _economic_significance(1.0, 1.0) == 1.0  # >= 0.005 -> 1.0
    assert _economic_significance(0.0, 1.0) == 0.0  # < 0.0001 -> 0.0


def test_the_economic_unknown_cases_are_zero():
    assert _economic_significance(None, 1.0) == 0.0
    assert _economic_significance(1.0, None) == 0.0
    assert _economic_significance(1.0, 0.0) == 0.0
    assert _economic_significance(1.0, -1.0) == 0.0


def test_the_sector_exact_match_returns_the_table_score():
    for name, score in list(_SECTOR_SCORES.items())[:5]:
        assert _sector_membership(name) == score


def test_the_sector_partial_match_returns_the_table_score():
    assert _sector_membership("Oil & Gas Services") == _SECTOR_SCORES["oil & gas"]
    assert _sector_membership("defense contractor") == _SECTOR_SCORES["defense"]


def test_the_sector_unknown_is_the_low_default():
    assert _sector_membership(None) == 0.1
    assert _sector_membership("") == 0.1
    assert _sector_membership("a sector not in the table") == 0.1


def test_the_contract_refuses_two_broken_bodies():
    def sigmoid_instead_of_ramps(market_cap, gdp):
        """The R157 defect: a sigmoid centred at 0.001 (~0.5 everywhere)."""
        import math

        if market_cap is None or gdp is None or gdp <= 0:
            return 0.0
        ratio = market_cap / gdp
        return 1.0 / (1.0 + math.exp(-10.0 * (ratio - 0.001)))

    def sector_unknown_returns_zero(sector):
        """Unknown sector -> 0.0: the docstring says 0.1 (low protection)."""
        if not sector:
            return 0.0
        s = sector.lower().strip()
        if s in _SECTOR_SCORES:
            return _SECTOR_SCORES[s]
        for key, score in _SECTOR_SCORES.items():
            if key in s or s in key:
                return score
        return 0.0

    for broken, contract in (
        (sigmoid_instead_of_ramps, ECON_CONTRACT),
        (sector_unknown_returns_zero, SECTOR_CONTRACT),
    ):
        try:
            contract.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(_economic_significance, ECON_CONTRACT)
    assert wrapped(0.001, 1.0) == 0.4
    assert getattr(wrapped, "__wrapped__", None) is _economic_significance
