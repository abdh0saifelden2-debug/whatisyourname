"""R344: hundred-and-ninth contract -- `SurvivalRegimeController.to_profile_dict` and
`apply_enforcement_outcome`, the two methods that state what was CLASSIFIED versus what
was ACTUALLY ENFORCED.

The docstrings state the distinction: `to_profile_dict` exports controller state for the
company profile, and its comment says "Whether the frozen classification was actually
acted on. False when the triage never reached a forecasting run, so a reader is never
told 'these variables were skipped' when the truth is 'they were only classified'".
`apply_enforcement_outcome` says the same from the other side: "The triage classifies
variables; the forecasting stage decides whether to act on that classification. Those are
two different facts, and the report needs both: without this, ``n_frozen_variables``
alone reads as 'these variables were not computed', which was precisely the misleading
part of F09."

Measured and pinned:

* **`frozen_enforced` defaults to False and `n_frozen_carried_forward` to 0** on a fresh
  controller (a triage that never reached forecasting claims nothing);
* `apply_enforcement_outcome` reads `frozen_enforced` and `frozen_carried_forward` from
  the forecast result (True + a 2-name list -> `True` / `2`), and **a result without the
  attributes leaves both at False / 0** (a bare `object()` does not raise);
* `to_profile_dict` has the **19 documented keys**, `regime_distribution` is an **empty
  dict for an empty timeline** and **normalised fractions summing to 1.0** for a
  populated one (0.7 / 0.3 for 7 normal + 3 company rows);
* `model_config_applied` is derived from `MODEL_CONFIG_CONSUMERS`, **not hand-maintained**:
  `fields` is the sorted consumer list (`['mc_n_paths']`) and `unwired_fields` is the
  remaining eight of the nine `ModelConfig` fields -- so the report cannot drift from the
  wiring (ledger R155).

**The discriminating case is the enforcement flag.** A body that set `frozen_enforced`
from `bool(triage.frozen_variables)` -- i.e. from the CLASSIFICATION -- still returns a
profile dict of the right shape and would tell the report "these variables were skipped"
when the truth is "they were only classified". The clause pins the False default.

NOT pinned here: the values the regime selected (`model_config`), and the recovery signal
(pinned by the recovery-signal contract).
"""

from __future__ import annotations

import types

import pandas as pd

from operator1.analysis.survival_regime_controller import (
    MODEL_CONFIG_CONSUMERS,
    SurvivalRegimeController,
    _model_config_field_names,
)
from operator1.contracts import Contract, ContractViolation

_PROFILE_KEYS = {
    "available",
    "current_regime",
    "is_survival",
    "regime_switches",
    "regime_distribution",
    "active_horizons",
    "primary_horizon",
    "n_active_variables",
    "n_frozen_variables",
    "n_priority_variables",
    "frozen_enforced",
    "n_frozen_carried_forward",
    "correlation_override",
    "copula_override",
    "early_warning_latest",
    "approaching_survival",
    "recovery_signal",
    "model_config",
    "model_config_applied",
}


def _controller(timeline: list[str] | None = None) -> SurvivalRegimeController:
    ctrl = SurvivalRegimeController()
    if timeline:
        ctrl.regime_timeline = pd.Series(
            timeline, index=pd.date_range("2024-01-01", periods=len(timeline), freq="D")
        )
        ctrl.current_regime = timeline[-1]
    return ctrl


def _ensures_profile(args, _kwargs, result) -> bool:
    ctrl = args[0] if args else None
    if not isinstance(result, dict):
        return False
    if set(result) != _PROFILE_KEYS:
        return False
    # THE RULE: the exported flag IS the controller's own attribute -- not something
    # derived from the triage classification (the F09 defect).
    if (
        isinstance(ctrl, SurvivalRegimeController)
        and result["frozen_enforced"] != ctrl.frozen_enforced
    ):
        return False
    if not isinstance(result["frozen_enforced"], bool):
        return False
    # the distribution is normalised (or empty)
    dist = result["regime_distribution"]
    if dist:
        total = sum(dist.values())
        if abs(total - 1.0) > 1e-3:
            return False
    # the applied-fields block is derived from the consumer table, not hand-written
    applied = result["model_config_applied"]
    if sorted(applied["fields"]) != sorted(MODEL_CONFIG_CONSUMERS):
        return False
    unwired = set(applied["unwired_fields"])
    return unwired == set(_model_config_field_names()) - set(MODEL_CONFIG_CONSUMERS)


def _ensures_enforcement(args, _kwargs, result) -> bool:
    ctrl = args[0]
    forecast = args[1]
    expected_flag = bool(getattr(forecast, "frozen_enforced", False))
    expected_n = len(getattr(forecast, "frozen_carried_forward", None) or [])
    # THE RULE: both fields come from the forecast result, never from the triage
    return ctrl.frozen_enforced == expected_flag and ctrl.n_frozen_carried_forward == expected_n


def _classified_not_enforced() -> SurvivalRegimeController:
    """A controller whose triage classified frozen variables but never enforced them."""
    ctrl = _controller(["company_survival"] * 5)
    ctrl.triage.frozen_variables = ["a", "b"]
    ctrl.frozen_enforced = False
    return ctrl


_PROFILE_CASES = (
    (_controller(),),
    (_controller(["normal"] * 7 + ["company_survival"] * 3),),
    (_controller(["normal"] * 10),),
    # THE discriminating case: classification says frozen, enforcement says no
    (_classified_not_enforced(),),
)
_ENFORCEMENT_CASES = (
    (
        _controller(["company_survival"] * 5),
        types.SimpleNamespace(frozen_enforced=True, frozen_carried_forward=["a", "b"]),
    ),
    (
        _controller(["company_survival"] * 5),
        types.SimpleNamespace(frozen_enforced=False),
    ),
    (_controller(["company_survival"] * 5), object()),
)

PROFILE_CONTRACT = Contract(
    name="to_profile_dict", requires=None, ensures=_ensures_profile, cases=_PROFILE_CASES
)
ENFORCEMENT_CONTRACT = Contract(
    name="apply_enforcement_outcome",
    requires=None,
    ensures=_ensures_enforcement,
    cases=_ENFORCEMENT_CASES,
)


def test_the_two_contracts_hold():
    assert PROFILE_CONTRACT.check(SurvivalRegimeController.to_profile_dict) == len(_PROFILE_CASES)
    assert ENFORCEMENT_CONTRACT.check(SurvivalRegimeController.apply_enforcement_outcome) == len(
        _ENFORCEMENT_CASES
    )


def test_a_fresh_controller_claims_nothing_about_enforcement():
    got = _controller().to_profile_dict()
    assert got["frozen_enforced"] is False
    assert got["n_frozen_carried_forward"] == 0
    assert got["regime_distribution"] == {}


def test_the_enforcement_outcome_comes_from_the_forecast_result():
    ctrl = _controller(["company_survival"] * 5)
    ctrl.apply_enforcement_outcome(
        types.SimpleNamespace(frozen_enforced=True, frozen_carried_forward=["a", "b"])
    )
    assert ctrl.frozen_enforced is True
    assert ctrl.n_frozen_carried_forward == 2
    # a result without the attributes resets both
    ctrl.apply_enforcement_outcome(object())
    assert ctrl.frozen_enforced is False
    assert ctrl.n_frozen_carried_forward == 0


def test_the_regime_distribution_is_normalised():
    got = _controller(["normal"] * 7 + ["company_survival"] * 3).to_profile_dict()
    assert abs(sum(got["regime_distribution"].values()) - 1.0) < 1e-4
    assert abs(got["regime_distribution"]["normal"] - 0.7) < 1e-4
    assert abs(got["regime_distribution"]["company_survival"] - 0.3) < 1e-4


def test_the_profile_has_the_nineteen_documented_keys():
    got = _controller().to_profile_dict()
    assert set(got) == _PROFILE_KEYS
    assert got["available"] is True


def test_the_applied_fields_are_derived_from_the_consumer_table():
    """R155: the report's "which fields a model reads" cannot drift from the wiring."""
    applied = _controller().to_profile_dict()["model_config_applied"]
    assert applied["fields"] == ["mc_n_paths"]
    assert len(applied["unwired_fields"]) == 8
    assert "mc_n_paths" not in applied["unwired_fields"]


def test_the_contract_refuses_a_body_that_sets_the_flag_from_the_classification():
    def flag_from_triage(self) -> dict:
        """The pre-F09 body: `frozen_enforced` read from the CLASSIFICATION."""
        out = SurvivalRegimeController.to_profile_dict(self)
        out["frozen_enforced"] = bool(self.triage.frozen_variables)
        return out

    ctrl = _classified_not_enforced()
    try:
        PROFILE_CONTRACT.check(flag_from_triage)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the classification-derived flag.
        pass
    else:
        raise AssertionError("the clause accepted frozen_enforced derived from the triage")
    assert not _ensures_profile((ctrl,), {}, flag_from_triage(ctrl)), (
        "the clause accepted a classification-derived enforcement flag"
    )
    # the real method keeps them separate
    assert ctrl.to_profile_dict()["frozen_enforced"] is False
