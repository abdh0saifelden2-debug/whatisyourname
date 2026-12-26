"""R327: ninety-second contract -- the two direction rules in `adaptive_thresholds`:
`_apply_floor`'s clamp and `_tighten_threshold`'s "raise the bar", and the sign bug in
the second one.

The module docstring states the safety design: "Replaces fixed textbook thresholds with
data-derived, sector-aware values ... Methods implemented: 1. Peer Percentile Thresholds
(Huber 1981) ... 2. BOCPD Deterioration Tightening (Adams & MacKay 2007): when a
company's own ratio series shows a recent structural downward shift, thresholds are
tightened by 20% to catch the decline earlier." The plan
(`plans/analysis-models-map.md:712`) states the floor's purpose: "All thresholds have
absolute floors to prevent over-adaptation (e.g., current_ratio floor = 0.3 regardless
of peers)."

**The defect this contract pins.** `_tighten_threshold` said "For 'lower is worse'
metrics: raise the threshold (higher bar)" and implemented it as
`threshold * (1.0 + factor)`. That only RAISES a POSITIVE threshold. `drawdown_252d_lt`
is **negative** and lower-is-worse, so multiplying by 1.2 moved it from **-0.40 to
-0.48** -- which triggers at a -48% drawdown instead of -40%: the "tightening" LOOSENED
the trigger for the one metric that carries a negative threshold. Measured, the
deterioration path is REACHABLE (a noisy prior window with a shifted recent window is
detected: `_detect_recent_deterioration` returns True), so this was not dead code.
Fixed by taking the direction from the sign: a negative lower-is-worse threshold moves
toward zero (-0.40 -> **-0.32**), which is what "raise the bar" means for a drawdown.
`current_ratio 1.0 -> 1.2`, `fcf_yield 0.0 -> 0.0` and `debt_to_equity_abs 3.0 -> 2.4`
are unchanged.

Also pinned here (the floor, which is correct and must stay correct): `_apply_floor`
clamps a threshold that would be LESS protective back to the floor -- `current_ratio
0.1 -> 0.3`, `debt_to_equity_abs 50.0 -> 20.0`, `drawdown_252d -0.60 -> -0.15` -- and
returns an unknown metric unchanged. **Recorded, not changed:** for `drawdown_252d` the
floor (-0.15) is STRICTER than the textbook default (-0.40), so the no-peer path
publishes -0.15 under method `textbook` and a -20% drawdown fires the flag where the
textbook default would not. That is the floor doing its documented job (it also blocks a
genuinely loose -0.07 peer percentile), and the textbook default is itself a documented
number in `threshold_registry`, so reconciling the two is an owner decision (rules 6-8).

The discriminating case is the SIGN: a body that computes `threshold * (1 + factor)`
for every lower-is-worse metric passes every positive case and loosens the drawdown.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.adaptive_thresholds import (
    _ABSOLUTE_FLOORS,
    _apply_floor,
    _detect_recent_deterioration,
    _tighten_threshold,
)
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=200, freq="D")


def _ensures_floor(args, _kwargs, result) -> bool:
    metric = args[0]
    threshold = args[1]
    if not isinstance(result, float):
        return False
    info = _ABSOLUTE_FLOORS.get(metric)
    if info is None:
        return result == threshold
    floor = info["floor"]
    # THE RULE: the clamp is protective in ONE direction -- never looser than the floor,
    # and a value already stricter than the floor is preserved.
    if info["direction"] == "lower_is_worse":
        # trigger when below X: a threshold BELOW the floor is too loose -> clamp up
        return result == max(threshold, floor)
    # trigger when above X: a threshold ABOVE the floor is too loose -> clamp down
    return result == min(threshold, floor)


def _ensures_tighten(args, _kwargs, result) -> bool:
    metric = args[0]
    threshold = args[1]
    if not isinstance(result, float):
        return False
    # THE RULE: "tighten" always makes the trigger MORE likely to fire.
    if metric in {"current_ratio", "fcf_yield", "drawdown_252d"}:
        # lower is worse -> the trigger bar is raised (a larger value)
        if threshold != 0.0:
            return result > threshold
        return result == threshold
    if metric == "debt_to_equity_abs":
        # higher is worse -> the trigger bar is lowered (a smaller value)
        return result < threshold
    return result == threshold


FLOOR_CASES = (
    ("current_ratio", 0.1),
    ("current_ratio", 1.0),
    ("current_ratio", 2.0),
    ("debt_to_equity_abs", 50.0),
    ("debt_to_equity_abs", 5.0),
    ("fcf_yield", -0.5),
    ("fcf_yield", 0.0),
    ("drawdown_252d", -0.60),
    ("drawdown_252d", -0.05),
    ("drawdown_252d", -0.40),
    ("not_a_metric", 42.0),
)

TIGHTEN_CASES = (
    ("current_ratio", 1.0),
    ("fcf_yield", 0.0),
    ("drawdown_252d", -0.40),
    ("drawdown_252d", -0.15),
    ("debt_to_equity_abs", 3.0),
    ("not_a_metric", 3.0),
)

FLOOR_CONTRACT = Contract(
    name="_apply_floor", requires=None, ensures=_ensures_floor, cases=FLOOR_CASES
)
TIGHTEN_CONTRACT = Contract(
    name="_tighten_threshold", requires=None, ensures=_ensures_tighten, cases=TIGHTEN_CASES
)


def test_the_floor_contract_holds():
    assert FLOOR_CONTRACT.check(_apply_floor) == len(FLOOR_CASES)


def test_the_tighten_contract_holds():
    assert TIGHTEN_CONTRACT.check(_tighten_threshold) == len(TIGHTEN_CASES)


def test_the_floor_clamps_a_loose_threshold_back_to_the_floor():
    assert _apply_floor("current_ratio", 0.1) == 0.3
    assert _apply_floor("debt_to_equity_abs", 50.0) == 20.0
    assert _apply_floor("drawdown_252d", -0.60) == -0.15
    assert _apply_floor("not_a_metric", 42.0) == 42.0


def test_the_floor_preserves_a_threshold_already_stricter_than_the_floor():
    assert _apply_floor("current_ratio", 2.0) == 2.0
    assert _apply_floor("debt_to_equity_abs", 5.0) == 5.0
    assert _apply_floor("drawdown_252d", -0.05) == -0.05


def test_tightening_a_negative_drawdown_threshold_moves_it_toward_zero():
    """R327: -0.40 used to become -0.48, which LOOSENED the trigger."""
    got = _tighten_threshold("drawdown_252d", -0.40)
    assert got > -0.40, f"the tighten moved the drawdown threshold the wrong way: {got}"
    assert abs(got - (-0.32)) < 1e-9, got
    assert _tighten_threshold("drawdown_252d", -0.15) > -0.15


def test_tightening_a_positive_threshold_raises_it_and_an_above_metric_lowers_it():
    assert abs(_tighten_threshold("current_ratio", 1.0) - 1.2) < 1e-9
    assert _tighten_threshold("fcf_yield", 0.0) == 0.0
    assert abs(_tighten_threshold("debt_to_equity_abs", 3.0) - 2.4) < 1e-9
    assert _tighten_threshold("not_a_metric", 3.0) == 3.0


def test_the_deterioration_path_is_reachable():
    """The tighten branch is live: a noisy prior with a shifted recent window is detected."""
    rng = np.random.default_rng(7)
    prior = -0.10 + rng.normal(0, 0.01, 137)
    recent = -0.60 + rng.normal(0, 0.01, 63)
    frame = pd.DataFrame({"drawdown_252d": np.concatenate([prior, recent])}, index=_INDEX)
    assert bool(_detect_recent_deterioration("drawdown_252d", frame)) is True


def test_the_contract_refuses_a_body_that_multiplies_a_negative_threshold():
    def multiplies_everything(metric: str, threshold: float, factor: float = 0.20) -> float:
        """The pre-R327 body: `threshold * (1 + factor)` for every lower-is-worse metric."""
        if metric in {"current_ratio", "fcf_yield", "drawdown_252d"}:
            return threshold * (1.0 + factor)
        if metric == "debt_to_equity_abs":
            return threshold * (1.0 - factor)
        return threshold

    try:
        TIGHTEN_CONTRACT.check(multiplies_everything)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the body that loosens the drawdown.
        pass
    else:
        raise AssertionError("the clause accepted a body that loosens a negative threshold")
    assert not _ensures_tighten(
        ("drawdown_252d", -0.40), {}, multiplies_everything("drawdown_252d", -0.40)
    ), "the clause accepted -0.48 as a tightening of -0.40"
