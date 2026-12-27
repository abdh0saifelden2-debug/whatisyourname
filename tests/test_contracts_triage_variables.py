"""R450: two-hundred-and-forty-second contract -- `analysis.
survival_regime_controller.triage_variables`, the regime -> variable triage
classification (active / priority / frozen).

The body: `tier_map = _get_tier_membership()`; `regime_triage =
_TRIAGE_TABLE.get(regime, _TRIAGE_TABLE["normal"])` (**an unknown regime falls
back to the normal row**); for each variable, `tier = tier_map.get(var, 3)`
(**an unmapped variable defaults to tier 3**) and `status =
regime_triage.get(tier, "active")`; the status is recorded in `triage_map` and
the variable appended to `priority_variables` + `active_variables` (priority is
a SUBSET of active), `active_variables`, or `frozen_variables`.

The triage table: normal = all active; company_survival / modified_survival /
extreme_survival = tier1 priority, tier2 priority, tier3 active, tier4 frozen,
tier5 frozen.

Measured and pinned (tier samples cash_and_equivalents=1, total_debt=2,
close=3, gross_margin=4, revenue=5, plus an unmapped_var):

* normal -> every variable **active**, no priority, no frozen;
* company_survival / modified_survival / extreme_survival -> the tier-1/2 pair
  **priority** (and also in active), close **active**, the tier-4/5 pair
  **frozen**, and the unmapped variable **active** (the tier-3 default);
* a bogus regime -> the normal row (all active);
* an empty variable list -> an empty result (empty map, empty lists).

**Discriminating cases:** the priority-is-active-subset rule, the tier-4/5
frozen split, the unmapped-variable tier-3 default, and the unknown-regime
normal fallback.

NOT pinned here: `run_survival_regime_controller` and the rest of the module.
"""

from __future__ import annotations

from operator1.analysis.survival_regime_controller import (
    _get_tier_membership,
    triage_variables,
)
from operator1.contracts import Contract, ContractViolation

_MEM = _get_tier_membership()
_BY_TIER = {}
for _v, _t in _MEM.items():
    _BY_TIER.setdefault(_t, _v)
_VARS = [
    _BY_TIER[1],
    _BY_TIER[2],
    _BY_TIER[3],
    _BY_TIER[4],
    _BY_TIER[5],
    "unmapped_var",
]
_TRIAGE_TABLE = {
    "normal": {1: "active", 2: "active", 3: "active", 4: "active", 5: "active"},
    "company_survival": {
        1: "priority",
        2: "priority",
        3: "active",
        4: "frozen",
        5: "frozen",
    },
    "modified_survival": {
        1: "priority",
        2: "priority",
        3: "active",
        4: "frozen",
        5: "frozen",
    },
    "extreme_survival": {
        1: "priority",
        2: "priority",
        3: "active",
        4: "frozen",
        5: "frozen",
    },
}


def _expected(regime: str, all_variables: list[str]):
    tier_map = _get_tier_membership()
    regime_triage = _TRIAGE_TABLE.get(regime, _TRIAGE_TABLE["normal"])
    triage_map: dict[str, str] = {}
    active: list[str] = []
    priority: list[str] = []
    frozen: list[str] = []
    for var in all_variables:
        tier = tier_map.get(var, 3)
        status = regime_triage.get(tier, "active")
        triage_map[var] = status
        if status == "priority":
            priority.append(var)
            active.append(var)
        elif status == "active":
            active.append(var)
        elif status == "frozen":
            frozen.append(var)
    return triage_map, active, priority, frozen


_CASES = (
    ("normal", _VARS),
    ("company_survival", _VARS),
    ("modified_survival", _VARS),
    ("extreme_survival", _VARS),
    ("bogus", _VARS),
    ("normal", []),
)


def _matches(result, regime, vars_) -> bool:
    tm, act, pri, frz = _expected(regime, vars_)
    return (
        result.triage_map == tm
        and result.active_variables == act
        and result.priority_variables == pri
        and result.frozen_variables == frz
    )


TRIAGE_CONTRACT = Contract(
    name="triage_variables",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(result, *args),
    cases=_CASES,
)


def test_the_triage_contract_holds():
    assert TRIAGE_CONTRACT.check(triage_variables) == len(_CASES)


def test_the_normal_regime_is_all_active():
    r = triage_variables("normal", _VARS)
    assert r.priority_variables == []
    assert r.frozen_variables == []
    assert r.active_variables == _VARS


def test_the_survival_regimes_split_priority_active_frozen():
    for regime in ("company_survival", "modified_survival", "extreme_survival"):
        r = triage_variables(regime, _VARS)
        assert r.priority_variables == [_BY_TIER[1], _BY_TIER[2]], regime
        assert r.frozen_variables == [_BY_TIER[4], _BY_TIER[5]], regime
        # priority is a subset of active
        assert set(r.priority_variables) <= set(r.active_variables), regime
        assert _BY_TIER[3] in r.active_variables, regime
        assert "unmapped_var" in r.active_variables, regime


def test_the_unknown_regime_falls_back_to_normal():
    r = triage_variables("bogus", _VARS)
    assert r.priority_variables == []
    assert r.frozen_variables == []
    assert r.active_variables == _VARS


def test_the_empty_variable_list():
    r = triage_variables("normal", [])
    assert r.triage_map == {}
    assert r.active_variables == []
    assert r.priority_variables == []
    assert r.frozen_variables == []


def test_the_contract_refuses_the_priority_not_active_mutation():
    def priority_not_active(regime: str, all_variables: list[str]):
        """Bad: priority variables are NOT also added to active (breaks the subset rule)."""
        from operator1.analysis.survival_regime_controller import (
            _TRIAGE_TABLE,
            VariableTriageResult,
            _get_tier_membership,
        )

        tier_map = _get_tier_membership()
        regime_triage = _TRIAGE_TABLE.get(regime, _TRIAGE_TABLE["normal"])
        result = VariableTriageResult()
        for var in all_variables:
            tier = tier_map.get(var, 3)
            status = regime_triage.get(tier, "active")
            result.triage_map[var] = status
            if status == "priority":
                result.priority_variables.append(var)
            elif status == "active":
                result.active_variables.append(var)
            elif status == "frozen":
                result.frozen_variables.append(var)
        return result

    assert not _matches(priority_not_active("company_survival", _VARS), "company_survival", _VARS)
    try:
        TRIAGE_CONTRACT.check(priority_not_active)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a priority set outside active.
        pass
    else:
        raise AssertionError("the clause accepted priority outside active")


def test_the_contract_refuses_the_unmapped_tier_mutation():
    def unmapped_frozen(regime: str, all_variables: list[str]):
        """Bad: unmapped variables default to tier 4 (frozen) instead of tier 3."""
        from operator1.analysis.survival_regime_controller import (
            _TRIAGE_TABLE,
            VariableTriageResult,
            _get_tier_membership,
        )

        tier_map = _get_tier_membership()
        regime_triage = _TRIAGE_TABLE.get(regime, _TRIAGE_TABLE["normal"])
        result = VariableTriageResult()
        for var in all_variables:
            tier = tier_map.get(var, 4)
            status = regime_triage.get(tier, "active")
            result.triage_map[var] = status
            if status == "priority":
                result.priority_variables.append(var)
                result.active_variables.append(var)
            elif status == "active":
                result.active_variables.append(var)
            elif status == "frozen":
                result.frozen_variables.append(var)
        return result

    assert not _matches(unmapped_frozen("company_survival", _VARS), "company_survival", _VARS)
    try:
        TRIAGE_CONTRACT.check(unmapped_frozen)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the wrong unmapped-tier default.
        pass
    else:
        raise AssertionError("the clause accepted a wrong unmapped-tier default")
