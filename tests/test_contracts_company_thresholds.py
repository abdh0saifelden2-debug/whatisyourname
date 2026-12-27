"""R453: two-hundred-and-forty-fifth contract -- `analysis.survival_mode.
_load_company_thresholds`, the single source for the company-survival
thresholds.

The body is a two-step source ladder (R119):

1. **primary** -- `threshold_registry.get_registry().survival_dict`: the six
   unified thresholds;
2. **fallback** -- `scoring_weights.get_survival_thresholds()` renamed to the
   `_lt`/`_gt` keys (`current_ratio -> current_ratio_lt`,
   `debt_to_equity -> debt_to_equity_abs_gt`, `fcf_yield -> fcf_yield_lt`,
   `drawdown_252d -> drawdown_252d_lt`, `conflict_intensity ->
   conflict_intensity_gt`, `inst_flow_momentum -> inst_flow_momentum_lt`);
3. **last resort** -- a 4-key literal (`current_ratio_lt 1.0`,
   `debt_to_equity_abs_gt 3.0`, `fcf_yield_lt 0.0`, `drawdown_252d_lt -0.40`)
   when both fail.

Measured and pinned (against the real registry):

* the result has **six keys** -- conflict_intensity_gt **0.7**,
  current_ratio_lt **1.0**, debt_to_equity_abs_gt **3.0**, drawdown_252d_lt
  **-0.4**, fcf_yield_lt **0.0**, inst_flow_momentum_lt **-0.15**;
* every value is a **float**;
* it equals `get_registry().survival_dict` exactly and is stable across calls.

**Discriminating cases:** the six key names (the `_lt`/`_gt` rename), the exact
values, the float coercion, and the registry equality.

NOT pinned here: `compute_survival_flags` and the rest of the module.
"""

from __future__ import annotations

from operator1.analysis.survival_mode import _load_company_thresholds
from operator1.analysis.threshold_registry import get_registry
from operator1.contracts import Contract, ContractViolation

_EXPECTED = {
    "current_ratio_lt": 1.0,
    "debt_to_equity_abs_gt": 3.0,
    "fcf_yield_lt": 0.0,
    "drawdown_252d_lt": -0.4,
    "conflict_intensity_gt": 0.7,
    "inst_flow_momentum_lt": -0.15,
}


def _matches(result) -> bool:
    if set(result.keys()) != set(_EXPECTED.keys()):
        return False
    for k, v in _EXPECTED.items():
        got = result[k]
        if not isinstance(got, float):
            return False
        if abs(got - v) > 1e-12:
            return False
    return True


_CASES = ((),)

THRESHOLDS_CONTRACT = Contract(
    name="_load_company_thresholds",
    requires=None,
    ensures=lambda _args, _kwargs, result: _matches(result),
    cases=_CASES,
)


def test_the_thresholds_contract_holds():
    assert THRESHOLDS_CONTRACT.check(_load_company_thresholds) == len(_CASES)


def test_the_six_values_reproduce():
    r = _load_company_thresholds()
    assert r["conflict_intensity_gt"] == 0.7
    assert r["current_ratio_lt"] == 1.0
    assert r["debt_to_equity_abs_gt"] == 3.0
    assert r["drawdown_252d_lt"] == -0.4
    assert r["fcf_yield_lt"] == 0.0
    assert r["inst_flow_momentum_lt"] == -0.15


def test_the_keys_are_the_renamed_lt_gt_forms():
    r = _load_company_thresholds()
    assert set(r) == {
        "current_ratio_lt",
        "debt_to_equity_abs_gt",
        "fcf_yield_lt",
        "drawdown_252d_lt",
        "conflict_intensity_gt",
        "inst_flow_momentum_lt",
    }


def test_every_value_is_a_float():
    r = _load_company_thresholds()
    assert all(isinstance(v, float) for v in r.values())


def test_it_equals_the_registry_dict():
    assert _load_company_thresholds() == get_registry().survival_dict


def test_the_contract_refuses_the_missing_inst_flow_mutation():
    def missing_key() -> dict[str, float]:
        """Bad: drops the inst_flow_momentum_lt key (the pre-R119 shape)."""
        r = dict(_EXPECTED)
        del r["inst_flow_momentum_lt"]
        return r

    assert set(missing_key()) != set(_load_company_thresholds())
    try:
        THRESHOLDS_CONTRACT.check(missing_key)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a missing threshold key.
        pass
    else:
        raise AssertionError("the clause accepted a missing threshold key")


def test_the_contract_refuses_the_wrong_value_mutation():
    def wrong_value() -> dict[str, float]:
        """Bad: the drawdown threshold is -0.30 instead of -0.40."""
        r = dict(_EXPECTED)
        r["drawdown_252d_lt"] = -0.30
        return r

    assert wrong_value() != _load_company_thresholds()
    try:
        THRESHOLDS_CONTRACT.check(wrong_value)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a wrong threshold value.
        pass
    else:
        raise AssertionError("the clause accepted a wrong threshold value")
