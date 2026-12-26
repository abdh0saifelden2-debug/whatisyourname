"""R317: eighty-second contract -- `threshold_registry`, the two view formats and the
layered composition.

The module docstring states the whole design:

    "Replaces 6 fragmented threshold sources with one layered composition:
     Code defaults -> scoring_weights.yml -> sector overrides -> adaptive calibration
     All consumers ... read from the same registry via ``get_registry()``. Two view
     formats:
     - ``survival_dict``: ``{"current_ratio_lt": 0.7, ...}`` for survival_mode.py
     - ``mc_dict``: ``{"current_ratio": ("lt", 0.7), ...}`` for monte_carlo.py"

Measured and pinned:

* `SurvivalThresholds` is **frozen** (immutable after construction) and its six field
  names encode the comparison direction in the `_lt`/`_gt` suffix;
* `survival_dict()` returns the SIX `_lt`/`_gt` keys with the threshold values;
* `mc_dict()` returns FOUR keys with the suffix **stripped** and the value as a
  `(operator, threshold)` tuple (`current_ratio` -> `("lt", 1.0)`);
* `get_registry()` is a **singleton** (two calls return the same object) and
  `reset_registry()` clears it so the next call builds a fresh one;
* the composition is layered: a `base_config` `survival_thresholds` block overrides the
  code defaults.

The discriminating case is the `mc_dict` transform: a body returning the survival_dict
shape (suffixed keys, bare floats) would satisfy "a dict of thresholds" and break every
monte_carlo consumer that unpacks `(operator, value)`.
"""

from __future__ import annotations

import dataclasses

from operator1.analysis.threshold_registry import (
    SurvivalThresholds,
    ThresholdRegistry,
    get_registry,
    reset_registry,
)
from operator1.contracts import Contract, ContractViolation

_SIX = {
    "current_ratio_lt",
    "debt_to_equity_abs_gt",
    "fcf_yield_lt",
    "drawdown_252d_lt",
    "conflict_intensity_gt",
    "inst_flow_momentum_lt",
}
_FOUR_MC = {"current_ratio", "debt_to_equity_abs", "fcf_yield", "drawdown_252d"}


def _registry() -> ThresholdRegistry:
    return ThresholdRegistry()


def _ensures_survival_dict(args, _kwargs, result) -> bool:
    obj = args[0]
    if not isinstance(result, dict):
        return False
    if set(result) != _SIX:
        return False
    # every value is the corresponding field on the frozen thresholds
    t = obj.survival
    return all(result[k] == getattr(t, k) for k in _SIX)


SURVIVAL_DICT_CONTRACT = Contract(
    name="survival_dict",
    requires=None,
    ensures=_ensures_survival_dict,
    cases=((_registry(),),),
)


def _ensures_mc_dict(args, _kwargs, result) -> bool:
    obj = args[0]
    if not isinstance(result, dict):
        return False
    if set(result) != _FOUR_MC:
        return False
    # every value is an (operator, threshold) tuple with the right direction
    t = obj.survival
    expected = {
        "current_ratio": ("lt", t.current_ratio_lt),
        "debt_to_equity_abs": ("gt", t.debt_to_equity_abs_gt),
        "fcf_yield": ("lt", t.fcf_yield_lt),
        "drawdown_252d": ("lt", t.drawdown_252d_lt),
    }
    return result == expected


MC_DICT_CONTRACT = Contract(
    name="mc_dict",
    requires=None,
    ensures=_ensures_mc_dict,
    cases=((_registry(),),),
)


def test_the_survival_dict_contract_holds():
    # both views are PROPERTIES: their getter is the callable the clause checks
    assert SURVIVAL_DICT_CONTRACT.check(ThresholdRegistry.survival_dict.fget) == 1


def test_the_mc_dict_contract_holds():
    assert MC_DICT_CONTRACT.check(ThresholdRegistry.mc_dict.fget) == 1


def test_the_thresholds_dataclass_is_frozen():
    """Immutable after construction (the docstring's 'frozen dataclass')."""
    assert dataclasses.is_dataclass(SurvivalThresholds)
    assert SurvivalThresholds.__dataclass_params__.frozen is True


def test_the_six_field_defaults():
    t = SurvivalThresholds()
    assert t.current_ratio_lt == 1.0
    assert t.debt_to_equity_abs_gt == 3.0
    assert t.fcf_yield_lt == 0.0
    assert t.drawdown_252d_lt == -0.40
    assert t.conflict_intensity_gt == 0.70
    assert t.inst_flow_momentum_lt == -0.15


def test_survival_dict_has_the_six_suffixed_keys():
    got = _registry().survival_dict
    assert set(got) == _SIX, set(got) ^ _SIX


def test_mc_dict_strips_the_suffix_and_pairs_the_operator():
    """The discriminating case: `(operator, threshold)` tuples, suffixed keys gone."""
    got = _registry().mc_dict
    assert set(got) == _FOUR_MC, set(got) ^ _FOUR_MC
    assert got["current_ratio"] == ("lt", 1.0)
    assert got["debt_to_equity_abs"] == ("gt", 3.0)
    assert all(isinstance(v, tuple) and len(v) == 2 for v in got.values())


def test_the_registry_is_a_singleton():
    reset_registry()
    a = get_registry()
    b = get_registry()
    assert a is b, "get_registry did not return the singleton"
    reset_registry()
    c = get_registry()
    assert c is not a, "reset_registry did not clear the singleton"
    reset_registry()


def test_the_composition_lets_the_config_override_the_code_defaults():
    """Layer 2 (scoring_weights.yml) beats layer 1 (code defaults)."""
    r = ThresholdRegistry(base_config={"survival_thresholds": {"current_ratio": 0.7}})
    assert r.survival.current_ratio_lt == 0.7, "the base config did not override the default"
    assert r.survival.debt_to_equity_abs_gt == 3.0  # untouched field keeps its default


def test_the_contract_refuses_two_broken_bodies():
    def survival_dict_with_mc_keys(obj: ThresholdRegistry) -> dict:
        """The mc_dict shape under the survival_dict name: suffixed keys gone."""
        return {k.replace("_lt", "").replace("_gt", ""): v for k, v in obj.survival_dict.items()}

    def mc_dict_with_bare_floats(obj: ThresholdRegistry) -> dict:
        """Floats instead of (operator, value) tuples: the operator is dropped."""
        return {k: v[1] for k, v in obj.mc_dict.items()}

    for broken, contract in (
        (survival_dict_with_mc_keys, SURVIVAL_DICT_CONTRACT),
        (mc_dict_with_bare_floats, MC_DICT_CONTRACT),
    ):
        try:
            contract.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_clause_holds_for_a_second_registry():
    """The rule for another registry, by hand (a property has no self in a wrapper)."""
    r = ThresholdRegistry(base_config={"survival_thresholds": {"current_ratio": 0.7}})
    assert MC_DICT_CONTRACT.ensures((r,), {}, r.mc_dict)
    assert r.mc_dict["current_ratio"] == ("lt", 0.7)
    assert SURVIVAL_DICT_CONTRACT.ensures((r,), {}, r.survival_dict)
