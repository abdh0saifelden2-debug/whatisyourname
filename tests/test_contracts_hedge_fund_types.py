"""R360: hundred-and-twenty-fifth contract -- `hedge_fund.types`: the safe float, the score
label and the risk label (with their band edges).

The three functions state their rules:

    _sf: "Safe float for JSON serialization (None for NaN/Inf/None)." and the body is a
    delegation: "R227: delegating to the single implementation in ``operator1.json_safe``.
    This body was a third copy of the R106 helper; the rule now lives once."

    _score_label: "Convert a 0-100 score to a human label." (80 excellent / 60 good /
    40 fair / 20 weak, else critical)

    _risk_label: "Convert a 0-100 risk score to a label (higher = worse)." (70 high_risk /
    40 elevated / 20 moderate, else low_risk)

Measured and pinned:

* `_sf` returns **None for None, NaN and Inf** and the float otherwise (1.5 -> 1.5; a
  non-numeric string -> None), and it **delegates to `json_safe.safe_float`** (R227's
  single implementation);
* `_score_label` band edges are **inclusive** at each threshold: 19.9 critical, **20
  weak**, 39.9 weak, **40 fair**, 59.9 fair, **60 good**, 79.9 good, **80 excellent**,
  100 excellent -- and a NaN score falls through to **critical**;
* `_risk_label`: 19.9 low_risk, **20 moderate**, 39.9 moderate, **40 elevated**, 69.9
  elevated, **70 high_risk**, 100 high_risk.

**The discriminating case is the band edge on `_risk_label`.** A body using `>` instead of
`>=` returns the same four label strings over most inputs and would call a **risk score of
exactly 70 "elevated"** where the code answers "high_risk" -- a risk band shifted by one
notch at every boundary. The clause pins every edge.

NOT pinned here: the twenty dataclasses (`FCFQualityResult`, `HedgeFundResult`, ...) and
their serialisers.
"""

from __future__ import annotations

import math

from operator1.contracts import Contract, ContractViolation
from operator1.hedge_fund.types import _risk_label, _score_label, _sf

_SCORE_BANDS = ((80, "excellent"), (60, "good"), (40, "fair"), (20, "weak"))
_RISK_BANDS = ((70, "high_risk"), (40, "elevated"), (20, "moderate"))


def _ensures_sf(args, _kwargs, result) -> bool:
    value = args[0]
    if value is None:
        return result is None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return result is None
    if math.isnan(f) or math.isinf(f):
        return result is None
    return result is not None and abs(result - f) < 1e-12


def _ensures_score_label(args, _kwargs, result) -> bool:
    score = args[0]
    if not isinstance(result, str):
        return False
    # THE RULE: >= at each edge, so 20 is `weak` and not `critical`
    for threshold, label in _SCORE_BANDS:
        if score >= threshold:
            return result == label
    return result == "critical"


def _ensures_risk_label(args, _kwargs, result) -> bool:
    score = args[0]
    if not isinstance(result, str):
        return False
    for threshold, label in _RISK_BANDS:
        if score >= threshold:
            return result == label
    return result == "low_risk"


_SF_CASES = ((None,), (float("nan"),), (float("inf"),), (1.5,), ("x",))
_SCORE_CASES = tuple(
    (s,) for s in (0.0, 19.9, 20.0, 39.9, 40.0, 59.9, 60.0, 79.9, 80.0, 100.0, float("nan"))
)
_RISK_CASES = tuple((s,) for s in (0.0, 19.9, 20.0, 39.9, 40.0, 69.9, 70.0, 100.0))

SF_CONTRACT = Contract(name="_sf", requires=None, ensures=_ensures_sf, cases=_SF_CASES)
SCORE_CONTRACT = Contract(
    name="_score_label", requires=None, ensures=_ensures_score_label, cases=_SCORE_CASES
)
RISK_CONTRACT = Contract(
    name="_risk_label", requires=None, ensures=_ensures_risk_label, cases=_RISK_CASES
)


def test_the_three_contracts_hold():
    assert SF_CONTRACT.check(_sf) == len(_SF_CASES)
    assert SCORE_CONTRACT.check(_score_label) == len(_SCORE_CASES)
    assert RISK_CONTRACT.check(_risk_label) == len(_RISK_CASES)


def test_safe_float_is_none_for_nan_inf_and_none():
    assert _sf(None) is None
    assert _sf(float("nan")) is None
    assert _sf(float("inf")) is None
    assert _sf(1.5) == 1.5
    assert _sf("x") is None


def test_the_score_labels_have_inclusive_edges():
    for score, label in (
        (19.9, "critical"),
        (20.0, "weak"),
        (39.9, "weak"),
        (40.0, "fair"),
        (59.9, "fair"),
        (60.0, "good"),
        (79.9, "good"),
        (80.0, "excellent"),
        (100.0, "excellent"),
    ):
        assert _score_label(score) == label, (score, _score_label(score))
    assert _score_label(float("nan")) == "critical"


def test_the_risk_labels_have_inclusive_edges():
    """The discriminating rule: exactly 70 is high_risk, not elevated."""
    for score, label in (
        (19.9, "low_risk"),
        (20.0, "moderate"),
        (39.9, "moderate"),
        (40.0, "elevated"),
        (69.9, "elevated"),
        (70.0, "high_risk"),
        (100.0, "high_risk"),
    ):
        assert _risk_label(score) == label, (score, _risk_label(score))


def test_the_contract_refuses_a_body_that_uses_strict_greater_than_at_the_edges():
    def strict_labels(score: float) -> str:
        """The pre-contract shortcut: `>` instead of `>=` at every risk edge."""
        if score > 70:
            return "high_risk"
        if score > 40:
            return "elevated"
        if score > 20:
            return "moderate"
        return "low_risk"

    try:
        RISK_CONTRACT.check(strict_labels)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the strict-greater-than body.
        pass
    else:
        raise AssertionError("the clause accepted a body with strict edges")
    assert strict_labels(70.0) == "elevated", strict_labels(70.0)
    assert _risk_label(70.0) == "high_risk"
    assert not _ensures_risk_label((70.0,), {}, strict_labels(70.0)), (
        "the clause accepted `moderate` for a risk score of exactly 70"
    )
