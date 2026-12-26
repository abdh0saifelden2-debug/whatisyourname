"""R339: hundred-and-fourth contract -- `survival_regime_controller`'s soft-transition
interpolation, the horizon compression tables and the crisis overrides.

The docstring states the design ("Instead of hard-switching all parameters simultaneously
when a regime changes, interpolates between old and new configs over a transition window.
This prevents discontinuities in model behavior") and the half-life arithmetic verbatim:
"Transition half-life in days (default 5). At halflife days, parameters are 50%
transitioned; at 2*halflife, 75%; at 3*halflife, 87.5%." The dimension-3 comment states
the purpose: "Horizon Compression ... From Boyd's OODA loop: compress the decision tempo
in crisis."

Measured and pinned:

* `get_soft_transition_config` **returns the current config unchanged** when there is no
  previous regime, when the previous equals the current, or when `days_since_switch <= 0`
  (measured: `company_survival` 20000 in all three cases);
* the **half-life arithmetic holds exactly**: at `days=5` the blend is **50%**
  (`mc_n_paths` 15000 from 10000 and 20000), at `days=10` **75%** (17500);
* **numeric fields interpolate, non-numeric switch immediately** (`mc_regime_filter`
  becomes `"crisis"` at day 1 rather than staying `None`);
* `get_active_horizons` compresses by regime: `normal` and `modified_survival` keep
  `252d`, `company_survival` drops it, `extreme_survival` keeps only `1d` and `5d`;
* `get_primary_horizon` is `252d` / `5d` / `21d` / `1d` for normal / company /
  modified / extreme;
* the crisis overrides: `get_crisis_correlation_override` is `None` for `normal` and
  `0.85` / `0.9` for company / extreme, and `get_copula_type_override` is `None` for
  `normal`, **`clayton`** for company/extreme and **`student_t`** for `modified_survival`
  (the docstring says "replace Gaussian copula with Student-t or Clayton" -- a measured
  first slip of mine was to assert only `clayton` and the clause refused `student_t`).

**The discriminating case is the interpolation weight.** A body that used a **linear**
blend (`days/halflife`) instead of the exponential `1 - exp(-days*ln2/halflife)` still
returns a config of the right shape and would be **50% at day 5 (same) but 100% at day
10 instead of 75%** -- i.e. it would fully switch after two half-lives. The clause pins
the 75% at day 10.

NOT pinned here: the `_MODEL_CONFIGS` values themselves (ledger R155 records that eight
of the nine fields have no consumer) and the `bound_survival_forecast` rules (pinned by
the forecast-bounds contract).
"""

from __future__ import annotations

from operator1.analysis.survival_regime_controller import (
    ModelConfig,
    get_active_horizons,
    get_copula_type_override,
    get_crisis_correlation_override,
    get_model_config,
    get_primary_horizon,
    get_soft_transition_config,
)
from operator1.contracts import Contract, ContractViolation

_REGIMES = ("normal", "company_survival", "modified_survival", "extreme_survival")


def _ensures_soft(args, _kwargs, result) -> bool:
    current = args[0]
    previous = args[1] if len(args) > 1 else None
    days = args[2] if len(args) > 2 else 0
    halflife = args[3] if len(args) > 3 else 5
    if not isinstance(result, ModelConfig):
        return False
    current_cfg = get_model_config(current)
    if previous is None or previous == current or days <= 0:
        return result == current_cfg
    import math

    previous_cfg = get_model_config(previous)
    lam = 1.0 - math.exp(-days * math.log(2) / max(halflife, 1))
    # THE RULE: exponential half-life interpolation, not a linear blend
    expected = (1 - lam) * previous_cfg.mc_n_paths + lam * current_cfg.mc_n_paths
    if abs(result.mc_n_paths - expected) > 1e-6:
        return False
    # non-numeric fields switch immediately
    return result.mc_regime_filter == current_cfg.mc_regime_filter


def _ensures_horizons(args, _kwargs, result) -> bool:
    regime = args[0]
    if not isinstance(result, dict):
        return False
    # THE RULE: crisis compresses the horizon set
    if regime == "normal":
        return set(result) == {"1d", "5d", "21d", "252d"}
    if regime == "extreme_survival":
        return set(result) == {"1d", "5d"}
    if regime == "company_survival":
        return set(result) == {"1d", "5d", "21d"}
    return set(result) == {"1d", "5d", "21d", "252d"}


def _ensures_primary(args, _kwargs, result) -> bool:
    regime = args[0]
    expected = {
        "normal": "252d",
        "company_survival": "5d",
        "modified_survival": "21d",
        "extreme_survival": "1d",
    }
    return result == expected.get(regime, expected["normal"])


def _ensures_corr(args, _kwargs, result) -> bool:
    regime = args[0]
    if regime == "normal":
        return result is None
    return result is not None and 0.0 <= result <= 1.0


def _ensures_copula(args, _kwargs, result) -> bool:
    """The crisis copula table: clayton for company/extreme, student_t for modified."""
    regime = args[0]
    if regime == "normal":
        return result is None
    if regime == "modified_survival":
        return result == "student_t"
    return result == "clayton"


_SOFT_CASES = (
    ("company_survival", None, 0),
    ("company_survival", "company_survival", 3),
    ("company_survival", "normal", 0),
    ("company_survival", "normal", 5),
    ("company_survival", "normal", 10),
    ("company_survival", "normal", 15),
    ("extreme_survival", "normal", 5),
)
_HORIZON_CASES = tuple((r,) for r in _REGIMES)

SOFT_CONTRACT = Contract(
    name="get_soft_transition_config", requires=None, ensures=_ensures_soft, cases=_SOFT_CASES
)
HORIZON_CONTRACT = Contract(
    name="get_active_horizons", requires=None, ensures=_ensures_horizons, cases=_HORIZON_CASES
)
PRIMARY_CONTRACT = Contract(
    name="get_primary_horizon", requires=None, ensures=_ensures_primary, cases=_HORIZON_CASES
)
CORR_CONTRACT = Contract(
    name="get_crisis_correlation_override",
    requires=None,
    ensures=_ensures_corr,
    cases=_HORIZON_CASES,
)
COPULA_CONTRACT = Contract(
    name="get_copula_type_override", requires=None, ensures=_ensures_copula, cases=_HORIZON_CASES
)


def test_the_five_contracts_hold():
    assert SOFT_CONTRACT.check(get_soft_transition_config) == len(_SOFT_CASES)
    assert HORIZON_CONTRACT.check(get_active_horizons) == len(_HORIZON_CASES)
    assert PRIMARY_CONTRACT.check(get_primary_horizon) == len(_HORIZON_CASES)
    assert CORR_CONTRACT.check(get_crisis_correlation_override) == len(_HORIZON_CASES)
    assert COPULA_CONTRACT.check(get_copula_type_override) == len(_HORIZON_CASES)


def test_the_soft_transition_is_the_identity_without_a_switch():
    current = get_model_config("company_survival")
    assert get_soft_transition_config("company_survival") == current
    assert get_soft_transition_config("company_survival", "company_survival", 3) == current
    assert get_soft_transition_config("company_survival", "normal", 0) == current


def test_the_half_life_arithmetic_is_fifty_then_seventy_five_percent():
    """The docstring's own numbers: 50% at the half-life, 75% at twice it."""
    at_5 = get_soft_transition_config("company_survival", "normal", 5)
    assert abs(at_5.mc_n_paths - 15000.0) < 1e-6, at_5.mc_n_paths
    at_10 = get_soft_transition_config("company_survival", "normal", 10)
    assert abs(at_10.mc_n_paths - 17500.0) < 1e-6, at_10.mc_n_paths
    at_15 = get_soft_transition_config("company_survival", "normal", 15)
    assert abs(at_15.mc_n_paths - 18750.0) < 1e-6, at_15.mc_n_paths


def test_non_numeric_fields_switch_immediately():
    blended = get_soft_transition_config("company_survival", "normal", 1)
    assert blended.mc_regime_filter == "crisis", blended.mc_regime_filter


def test_the_horizon_tables_compress_by_regime():
    assert set(get_active_horizons("normal")) == {"1d", "5d", "21d", "252d"}
    assert set(get_active_horizons("company_survival")) == {"1d", "5d", "21d"}
    assert set(get_active_horizons("extreme_survival")) == {"1d", "5d"}
    assert get_primary_horizon("normal") == "252d"
    assert get_primary_horizon("company_survival") == "5d"
    assert get_primary_horizon("modified_survival") == "21d"
    assert get_primary_horizon("extreme_survival") == "1d"


def test_the_crisis_overrides_are_none_in_normal_and_set_in_survival():
    assert get_crisis_correlation_override("normal") is None
    assert get_crisis_correlation_override("company_survival") == 0.85
    assert get_crisis_correlation_override("extreme_survival") == 0.9
    assert get_copula_type_override("normal") is None
    assert get_copula_type_override("company_survival") == "clayton"
    assert get_copula_type_override("modified_survival") == "student_t"


def test_the_contract_refuses_a_body_that_uses_a_linear_transition():
    def linear_blend(
        current_regime: str,
        previous_regime: str | None = None,
        days_since_switch: int = 0,
        halflife: int = 5,
    ) -> ModelConfig:
        """The pre-contract shortcut: `lam = days / halflife` (linear, reaches 1 at 2x)."""
        current = get_model_config(current_regime)
        if previous_regime is None or previous_regime == current_regime or days_since_switch <= 0:
            return current
        previous = get_model_config(previous_regime)
        lam = min(1.0, days_since_switch / max(halflife, 1))
        blended = {
            "mc_n_paths": (1 - lam) * previous.mc_n_paths + lam * current.mc_n_paths,
            "mc_regime_filter": current.mc_regime_filter,
        }
        return ModelConfig(**blended)

    try:
        SOFT_CONTRACT.check(linear_blend)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the linear blend.
        pass
    else:
        raise AssertionError("the clause accepted a linear transition")
    assert not _ensures_soft(
        ("company_survival", "normal", 10), {}, linear_blend("company_survival", "normal", 10)
    ), "the clause accepted 100% at day 10 instead of 75%"
