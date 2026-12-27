"""R370: hundred-and-thirty-fifth contract -- `financial_health`'s composite label bands
and the sector cross-sectional scorer.

The two docstrings state their rules:

    _composite_label: "Map a composite score to a categorical label." over
    `_LABEL_THRESHOLDS = [(20, Critical), (40, Weak), (60, Fair), (80, Strong),
    (100.1, Excellent)]` with a NaN guard returning "Unknown".

    _cross_sectional_score: "Score 0-100 based on sector reference range. Uses linear
    interpolation between [p10, p25, median, p75, p90] breakpoints. Value at sector
    median = 50, at p90 = 90, etc."

Measured and pinned:

* **the composite label bands** are strict `<` at each threshold and inclusive at the
  lower edge: 19.9 Critical, **20 Weak**, 39.9 Weak, **40 Fair**, 59.9 Fair, **60
  Strong**, 79.9 Strong, **80 Excellent**, 100 Excellent; a **NaN score gives "Unknown"**;
* **`_cross_sectional_score` interpolates linearly between the five anchor points**
  `[10, 25, 50, 75, 90]`: for a `[10,20,30,40,50]` range, 15 -> **17.5**, 25 -> 37.5,
  35 -> 62.5, 45 -> 82.5, and the anchors themselves are exact (10 -> 10, 30 -> 50, 50 ->
  90);
* **below p10 clamps to `max(0, 5)` and above p90 to `min(100, 95)`** (5 -> 5.0, 60 ->
  95.0);
* **`higher_is_better=False` reverses the breakpoints** so the same value scores
  mirrored (5 -> 95.0, 45 -> 17.5 for the lower-is-better flag);
* **NaN and None return NaN** (the metric was never measured).

**The discriminating case is the `higher_is_better=False` reversal.** A body that ignored
the flag still returns a 0-100 float for every input and would score a **high-bad metric
(like leverage) as if high were good** -- the sign of the sector percentile inverted. The
clause pins the mirrored value.

NOT pinned here: `compute_altman_z_score`, the Beneish M-score, the liquidity runway, the
tier scores' inputs and `compute_financial_health`'s orchestration.
"""

from __future__ import annotations

import math

from operator1.contracts import Contract, ContractViolation
from operator1.models.financial_health import (
    _LABEL_THRESHOLDS,
    _composite_label,
    _cross_sectional_score,
)

_RANGE = [10.0, 20.0, 30.0, 40.0, 50.0]
_ANCHORS = [10.0, 25.0, 50.0, 75.0, 90.0]


def _ensures_label(args, _kwargs, result) -> bool:
    score = args[0]
    if not isinstance(result, str):
        return False
    if isinstance(score, float) and math.isnan(score):
        return result == "Unknown"
    # THE RULE: strict `<` at each threshold, else Excellent
    for threshold, label in _LABEL_THRESHOLDS:
        if score < threshold:
            return result == label
    return result == "Excellent"


def _ensures_cross_sectional(args, kwargs, result) -> bool:
    value = args[0]
    sector_range = args[1]
    higher_is_better = args[2] if len(args) > 2 else kwargs.get("higher_is_better", True)
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return isinstance(result, float) and math.isnan(result)
    if len(sector_range) != 5:
        return False
    bp = list(sector_range) if higher_is_better else list(sector_range)[::-1]
    # THE RULE: linear interpolation between the five anchors
    for i in range(len(bp) - 1):
        lo, hi = min(bp[i], bp[i + 1]), max(bp[i], bp[i + 1])
        if lo <= value <= hi:
            if abs(bp[i + 1] - bp[i]) < 1e-12:
                return abs(result - _ANCHORS[i]) < 1e-9
            frac = (value - bp[i]) / (bp[i + 1] - bp[i])
            expected = _ANCHORS[i] + frac * (_ANCHORS[i + 1] - _ANCHORS[i])
            return abs(result - expected) < 1e-9
    # THE RULE: clamp below p10 and above p90
    if (higher_is_better and value < bp[0]) or (not higher_is_better and value > bp[0]):
        return abs(result - max(0.0, 5.0)) < 1e-9
    return abs(result - min(100.0, 95.0)) < 1e-9


_LABEL_CASES = tuple(
    (score,) for score in (float("nan"), 0.0, 19.9, 20.0, 39.9, 40.0, 59.9, 60.0, 79.9, 80.0, 100.0)
)
_SCORE_CASES = (
    (15.0, _RANGE),
    (25.0, _RANGE),
    (35.0, _RANGE, False),
    (5.0, _RANGE),
    (60.0, _RANGE),
    (10.0, _RANGE),
    (30.0, _RANGE),
    (50.0, _RANGE),
    (float("nan"), _RANGE),
    (None, _RANGE),
)

LABEL_CONTRACT = Contract(
    name="_composite_label", requires=None, ensures=_ensures_label, cases=_LABEL_CASES
)
SCORE_CONTRACT = Contract(
    name="_cross_sectional_score",
    requires=None,
    ensures=_ensures_cross_sectional,
    cases=_SCORE_CASES,
)


def test_the_two_contracts_hold():
    assert LABEL_CONTRACT.check(_composite_label) == len(_LABEL_CASES)
    assert SCORE_CONTRACT.check(_cross_sectional_score) == len(_SCORE_CASES)


def test_the_composite_label_bands_and_the_nan_case():
    for score, label in (
        (19.9, "Critical"),
        (20.0, "Weak"),
        (39.9, "Weak"),
        (40.0, "Fair"),
        (59.9, "Fair"),
        (60.0, "Strong"),
        (79.9, "Strong"),
        (80.0, "Excellent"),
        (100.0, "Excellent"),
    ):
        assert _composite_label(score) == label, (score, _composite_label(score))
    assert _composite_label(float("nan")) == "Unknown"
    assert len(_LABEL_THRESHOLDS) == 5


def test_the_cross_sectional_score_interpolates_between_the_anchors():
    assert _cross_sectional_score(10.0, _RANGE) == 10.0
    assert _cross_sectional_score(30.0, _RANGE) == 50.0
    assert _cross_sectional_score(50.0, _RANGE) == 90.0
    for value, expected in ((15.0, 17.5), (25.0, 37.5), (35.0, 62.5), (45.0, 82.5)):
        assert abs(_cross_sectional_score(value, _RANGE) - expected) < 1e-9, (value, expected)


def test_the_score_clamps_below_p10_and_above_p90():
    assert _cross_sectional_score(5.0, _RANGE) == 5.0
    assert _cross_sectional_score(60.0, _RANGE) == 95.0


def test_the_higher_is_better_flag_reverses_the_breakpoints():
    """The discriminating rule: a high-bad metric must score the mirror image."""
    assert abs(_cross_sectional_score(5.0, _RANGE, higher_is_better=False) - 95.0) < 1e-9
    assert abs(_cross_sectional_score(45.0, _RANGE, higher_is_better=False) - 17.5) < 1e-9
    assert _cross_sectional_score(30.0, _RANGE, higher_is_better=False) == 50.0


def test_nan_and_none_return_nan():
    assert math.isnan(_cross_sectional_score(float("nan"), _RANGE))
    assert math.isnan(_cross_sectional_score(None, _RANGE))


def test_the_contract_refuses_a_body_that_ignores_higher_is_better():
    def ignores_flag(value: float, sector_range: list[float], higher_is_better: bool = True):
        """The pre-contract shortcut: the flag is accepted and never used."""
        return _cross_sectional_score(value, sector_range, higher_is_better=True)

    try:
        SCORE_CONTRACT.check(ignores_flag)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the direction-blind body.
        pass
    else:
        raise AssertionError("the clause accepted a body that ignores higher_is_better")
    assert abs(ignores_flag(5.0, _RANGE, False) - 5.0) < 1e-9
    assert not _ensures_cross_sectional(
        (5.0, _RANGE, False), {}, ignores_flag(5.0, _RANGE, False)
    ), "the clause accepted 5.0 where a low-is-better metric scores 95.0"
