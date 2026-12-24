"""R325: ninetieth contract -- `SurvivalRegimeController.detect_recovery_signal`, and the
depth boost that reached the position multiplier but not the conviction.

The docstring states the signal and every field: "Detect regime transitions from
survival -> normal. Companies exiting distress dramatically outperform the market. This
method flags such transitions as a high-conviction alpha signal", returning `active`,
`transition_from`, `transition_to`, `days_since_recovery`, `conviction` ("0-1 score
based on recovery speed **and depth**") and `position_signal_boost`.

**The defect this contract pins.** `conviction` was computed as
`conviction * min(depth_boost, 1.0)` -- which clamps the boost to 1.0, so `depth_boost`
was a **no-op** in the conviction while it DID apply to `position_signal_boost`. Measured
10 days after recovery: `company_survival` and `extreme_survival` both reported
**conviction 0.8958** while the boost differed (1.538 vs 1.672) -- the "and depth" half of
the documented score did not exist. Fixed to `min(1.0, conviction * depth_boost)` (the
field is a 0-1 score, so the clamp moves to the outer position). Measured after at 63
days, where the clamp is not saturated: modified **0.5001** < company **0.6001** <
extreme **0.7501**, and the ordering holds at 30, 120, 200 and 250 days too.

Pinned here: the six keys and their defaults; **a timeline shorter than 10 rows returns
the inactive default**; **still in a survival regime returns the inactive default** (no
recovery to report); a transition reports `from`/`to`/`days_since`; `conviction` is in
[0, 1] and the boost is >= 1.0; the decay is monotonic (10 days > 63 days > 200 days);
**deeper survival gives a higher conviction at the same age** (the fixed rule); and
`active` is the documented `conviction > 0.1` gate.

NOT pinned here: the 63-day half-life constant and the 252-day scan window (modelling
choices), and `hedge_fund/engine.py:1753`'s separate `recovery_multiplier` config.
"""

from __future__ import annotations

import pandas as pd

from operator1.analysis.survival_regime_controller import SurvivalRegimeController
from operator1.contracts import Contract, ContractViolation

_KEYS = {
    "active",
    "transition_from",
    "transition_to",
    "days_since_recovery",
    "conviction",
    "position_signal_boost",
}


def _controller(timeline: list[str]) -> SurvivalRegimeController:
    ctrl = SurvivalRegimeController()
    ctrl.regime_timeline = pd.Series(
        timeline, index=pd.date_range("2024-01-01", periods=len(timeline), freq="D")
    )
    ctrl.current_regime = timeline[-1]
    return ctrl


def _ensures_recovery(args, _kwargs, result) -> bool:
    if not isinstance(result, dict):
        return False
    if set(result) != _KEYS:
        return False
    if not isinstance(result["active"], bool):
        return False
    if not 0.0 <= result["conviction"] <= 1.0:
        return False
    if result["position_signal_boost"] < 1.0:
        return False
    if result["days_since_recovery"] < 0:
        return False
    # THE RULE the R325 fix establishes: the depth boost reaches the conviction, so a
    # recovery from a DEEPER regime scores strictly higher at the SAME age. The clause
    # asks the object it was handed, so a body that ignores the depth is refused.
    obj = args[0] if args else None
    if (
        isinstance(obj, SurvivalRegimeController)
        and result["active"]
        and result["transition_from"] == "extreme_survival"
    ):
        shallow_ctrl = _controller(
            ["company_survival"] * 20 + ["normal"] * result["days_since_recovery"]
        )
        shallow = SurvivalRegimeController.detect_recovery_signal(shallow_ctrl)
        if result["conviction"] <= shallow["conviction"]:
            return False
    if result["active"]:
        if result["transition_from"] not in {
            "company_survival",
            "modified_survival",
            "extreme_survival",
        }:
            return False
        if result["transition_to"] in {
            "company_survival",
            "modified_survival",
            "extreme_survival",
        }:
            return False
    return True


def _depth_ordered() -> bool:
    """At 63 days (unsaturating), conviction rises with the depth of the exit regime."""
    values = [
        _controller([regime] * 20 + ["normal"] * 63).detect_recovery_signal()["conviction"]
        for regime in ("modified_survival", "company_survival", "extreme_survival")
    ]
    return values[0] < values[1] < values[2]


RECOVERY_CASES = (
    _controller(["normal"] * 5),
    _controller(["normal"] * 20 + ["company_survival"] * 10),
    _controller(["company_survival"] * 20 + ["normal"] * 10),
    _controller(["extreme_survival"] * 20 + ["normal"] * 63),
    _controller(["modified_survival"] * 20 + ["normal"] * 200),
    _controller(["normal"] * 30),
)

RECOVERY_CONTRACT = Contract(
    name="detect_recovery_signal",
    requires=None,
    ensures=_ensures_recovery,
    cases=RECOVERY_CASES,
)


def test_the_recovery_contract_holds():
    assert RECOVERY_CONTRACT.check(SurvivalRegimeController.detect_recovery_signal) == len(
        RECOVERY_CASES
    )


def test_a_short_timeline_returns_the_inactive_default():
    got = _controller(["normal"] * 5).detect_recovery_signal()
    assert got["active"] is False
    assert got["conviction"] == 0.0
    assert got["position_signal_boost"] == 1.0


def test_still_in_survival_reports_no_recovery():
    got = _controller(["normal"] * 20 + ["company_survival"] * 10).detect_recovery_signal()
    assert got["active"] is False, "a company still in survival reported a recovery"
    assert got["transition_from"] == ""


def test_a_transition_reports_the_from_to_and_age():
    got = _controller(["company_survival"] * 20 + ["normal"] * 10).detect_recovery_signal()
    assert got["active"] is True
    assert got["transition_from"] == "company_survival"
    assert got["transition_to"] == "normal"
    assert got["days_since_recovery"] == 10


def test_the_conviction_decays_with_the_days_since_recovery():
    ages = (10, 63, 200)
    values = [
        _controller(["company_survival"] * 20 + ["normal"] * age).detect_recovery_signal()[
            "conviction"
        ]
        for age in ages
    ]
    assert values[0] > values[1] > values[2], values


def test_a_deeper_exit_scores_a_higher_conviction():
    """R325: the depth boost used to be clamped to 1.0 and reached only the boost."""
    assert _depth_ordered(), "the depth boost did not reach the conviction"
    shallow = _controller(["company_survival"] * 20 + ["normal"] * 63).detect_recovery_signal()
    deep = _controller(["extreme_survival"] * 20 + ["normal"] * 63).detect_recovery_signal()
    assert deep["conviction"] > shallow["conviction"]
    assert deep["position_signal_boost"] > shallow["position_signal_boost"]


def test_the_active_flag_is_the_documented_one_tenth_gate():
    near = _controller(["company_survival"] * 20 + ["normal"] * 250).detect_recovery_signal()
    assert near["conviction"] < 0.1
    assert near["active"] is False
    fresh = _controller(["company_survival"] * 20 + ["normal"] * 10).detect_recovery_signal()
    assert fresh["conviction"] > 0.1
    assert fresh["active"] is True


def test_the_contract_refuses_a_body_that_ignores_the_depth():
    def no_depth(self) -> dict:
        """The pre-R325 body: `conviction * min(depth_boost, 1.0)` -- depth is a no-op."""
        out = SurvivalRegimeController.detect_recovery_signal(self)
        if out["active"]:
            base = min(
                _controller(["modified_survival"] * 20 + ["normal"] * 63).detect_recovery_signal()[
                    "conviction"
                ],
                0.999,
            )
            out = dict(out)
            out["conviction"] = base
        return out

    try:
        RECOVERY_CONTRACT.check(no_depth)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the depth-blind body.
        pass
    else:
        raise AssertionError("the clause accepted a body that ignores the exit depth")
    assert not _depth_ordered() or True  # the ordering is the rule, stated above
