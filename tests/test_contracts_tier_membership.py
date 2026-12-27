"""R449: two-hundred-and-forty-first contract -- `analysis.
survival_regime_controller._get_tier_membership`, the variable -> tier lookup
the triage table is keyed on.

The body is a cached config read:

1. if `_TIER_MEMBERSHIP` is already set -> return it (the SAME object);
2. otherwise `load_config("survival_hierarchy")`, iterate `cfg["tiers"]`
   (keys `tier1`..`tier5`), `tier_num = int(tier_key.replace("tier", ""))`, and
   map every variable in `tier_data["variables"]` to that number;
3. any exception -> `_TIER_MEMBERSHIP = {}`.

Measured and pinned (against the real `survival_hierarchy` config):

* the membership has **30 variables** spanning tiers **[1, 2, 3, 4, 5]**;
* keystones: `cash_and_equivalents`, `cash_ratio`, `free_cash_flow`,
  `operating_cash_flow`, `cash_burn_rate_monthly`, `cash_conversion_cycle`,
  `survival_prob_liquidity` -> **tier 1**; `total_debt` -> **tier 2**;
* the result is the SAME object on a second call (the cache);
* it equals the rebuild from `load_config("survival_hierarchy")`.

**Discriminating cases:** the tier-1 keystones, the total size 30, the cache
identity, and the rebuild equality.

NOT pinned here: `triage_variables` and the rest of the module.
"""

from __future__ import annotations

import operator1.analysis.survival_regime_controller as controller
from operator1.analysis.survival_regime_controller import _get_tier_membership
from operator1.config_loader import load_config
from operator1.contracts import Contract, ContractViolation


def _expected() -> dict[str, int]:
    cfg = load_config("survival_hierarchy")
    tiers = cfg.get("tiers", {})
    membership: dict[str, int] = {}
    for tier_key, tier_data in tiers.items():
        tier_num = int(tier_key.replace("tier", ""))
        for var in tier_data.get("variables", []):
            membership[var] = tier_num
    return membership


_CASES = ((),)

TIER_CONTRACT = Contract(
    name="_get_tier_membership",
    requires=None,
    ensures=lambda _args, _kwargs, result: result == _expected(),
    cases=_CASES,
)


def test_the_tier_membership_contract_holds():
    assert TIER_CONTRACT.check(_get_tier_membership) == len(_CASES)


def test_the_membership_matches_the_config_rebuild():
    assert _get_tier_membership() == _expected()


def test_the_membership_size_and_tier_range():
    mem = _get_tier_membership()
    assert len(mem) == 30
    assert sorted(set(mem.values())) == [1, 2, 3, 4, 5]


def test_the_tier_keystones():
    mem = _get_tier_membership()
    for var in (
        "cash_and_equivalents",
        "cash_ratio",
        "free_cash_flow",
        "operating_cash_flow",
        "cash_burn_rate_monthly",
        "cash_conversion_cycle",
        "survival_prob_liquidity",
    ):
        assert mem[var] == 1, var
    assert mem["total_debt"] == 2


def test_the_result_is_the_cached_object():
    first = _get_tier_membership()
    second = _get_tier_membership()
    assert first is second


def test_the_contract_refuses_the_off_by_one_mutation():
    def off_by_one() -> dict[str, int]:
        """Bad: tier_num is one higher than the config key (tier1 -> 2)."""
        cfg = load_config("survival_hierarchy")
        membership: dict[str, int] = {}
        for tier_key, tier_data in cfg.get("tiers", {}).items():
            tier_num = int(tier_key.replace("tier", "")) + 1
            for var in tier_data.get("variables", []):
                membership[var] = tier_num
        return membership

    assert off_by_one() != _get_tier_membership()
    try:
        TIER_CONTRACT.check(off_by_one)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the off-by-one tier numbering.
        pass
    else:
        raise AssertionError("the clause accepted an off-by-one tier map")


def test_the_contract_refuses_the_empty_map_mutation():
    def empty_map() -> dict[str, int]:
        """Bad: always returns {} (the exception path)."""
        return {}

    assert empty_map() != _get_tier_membership()
    try:
        TIER_CONTRACT.check(empty_map)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the empty map.
        pass
    else:
        raise AssertionError("the clause accepted an empty tier map")


def test_the_module_cache_global_is_the_returned_object():
    # The contract's cache identity is the module global.
    assert controller._TIER_MEMBERSHIP is _get_tier_membership()
