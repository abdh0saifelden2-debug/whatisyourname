"""R361: hundred-and-twenty-sixth contract -- `hedge_fund.multi_freq_metrics.test_frequency_coherence`,
the gate that decides whether per-frequency scores may be merged.

The docstring states the contract: "Test whether frequency results are coherent before
merging. Returns (coherence_score 0-1, action: merge/flag_disagreement/use_single_freq)."
The body states the formula at its sites: "Direction agreement: are all above or below
50?" and "Magnitude agreement: coefficient of variation" with
`coherence = 0.6 * direction_agreement + 0.4 * magnitude_agreement`, then
`>= 0.7 merge`, `>= threshold flag_disagreement`, else `use_single_freq`.

Measured and pinned:

* **fewer than two frequencies -> `(1.0, "use_single_freq")`** (both `{}` and a single
  entry);
* **direction agreement is binary**: all values on the same side of 50 gives the 0.6
  term (`80/80` -> **1.0**), a straddle gives 0 (`40/60` -> **0.32**, i.e. only the
  magnitude term survives);
* the magnitude term is `max(0, 1 - cv)` where `cv = std / |mean|` (`80/82/81` -> **0.996
  merge**);
* **the three actions** follow the thresholds: `80/80` -> **merge**, `40/60` -> **0.32
  flag_disagreement** (at the default 0.3), `50/100` -> **0.267 use_single_freq**;
* a caller **threshold** shifts the middle band (`0.5` makes 0.32 use_single_freq, `0.0`
  makes it flag_disagreement);
* **a NaN value poisons the coherence to `(0.0, "use_single_freq")`** (measured).

**The discriminating case is the direction term.** A body that computed only the
magnitude agreement still returns a 0-1 score and would **merge `40/60`**, which are on
opposite sides of 50 -- the two frequencies disagree about which direction the metric is
pointing. The clause pins the 0.32.

NOT pinned here: the per-frequency merges (`compute_momentum_multi_freq`,
`compute_dcf_multi_freq`, \u2026), which call the scoring models.
"""

from __future__ import annotations

import numpy as np

from operator1.contracts import Contract, ContractViolation

# the FUNCTION is named `test_...`, so pytest would collect it as a test and ask
# for a `freq_scores` fixture -- import it under an alias (a measured collection error).
from operator1.hedge_fund.multi_freq_metrics import (
    test_frequency_coherence as frequency_coherence,
)


def _ensures_coherence(args, kwargs, result) -> bool:
    freq_scores = args[0]
    threshold = args[1] if len(args) > 1 else kwargs.get("threshold", 0.3)
    if not isinstance(result, tuple) or len(result) != 2:
        return False
    score, action = result
    if not isinstance(action, str):
        return False
    # THE RULE: fewer than two frequencies cannot disagree
    if len(freq_scores) < 2:
        return score == 1.0 and action == "use_single_freq"
    values = list(freq_scores.values())
    directions = {1 if v > 50 else -1 for v in values}
    direction_agreement = 1.0 if len(directions) == 1 else 0.0
    mean_v = float(np.mean(values))
    std_v = float(np.std(values))
    cv = std_v / max(abs(mean_v), 1e-6)
    magnitude_agreement = max(0.0, 1.0 - cv)
    # THE RULE: 0.6 direction + 0.4 magnitude
    expected = 0.6 * direction_agreement + 0.4 * magnitude_agreement
    if abs(float(score) - round(expected, 3)) > 1e-9:
        return False
    if expected >= 0.7:
        return action == "merge"
    if expected >= threshold:
        return action == "flag_disagreement"
    return action == "use_single_freq"


_CASES = (
    ({"Q": 80.0, "A": 82.0, "S": 81.0},),
    ({"Q": 40.0, "A": 60.0},),
    ({"Q": 80.0, "A": 80.0},),
    ({"Q": 50.0, "A": 100.0},),
    ({"Q": 80.0},),
    ({},),
    ({"Q": 80.0, "A": float("nan")},),
    ({"Q": 40.0, "A": 60.0}, 0.5),
    ({"Q": 40.0, "A": 60.0}, 0.0),
)

COHERENCE_CONTRACT = Contract(
    name="test_frequency_coherence",
    requires=None,
    ensures=_ensures_coherence,
    cases=_CASES,
)


def test_the_coherence_contract_holds():
    assert COHERENCE_CONTRACT.check(frequency_coherence) == len(_CASES)


def test_fewer_than_two_frequencies_uses_a_single_frequency():
    assert frequency_coherence({}) == (1.0, "use_single_freq")
    assert frequency_coherence({"Q": 80.0}) == (1.0, "use_single_freq")


def test_direction_agreement_is_the_sixty_percent_term():
    """The discriminating rule: a straddle of 50 loses the whole direction term."""
    merged = frequency_coherence({"Q": 80.0, "A": 80.0})
    assert merged == (1.0, "merge")
    straddle = frequency_coherence({"Q": 40.0, "A": 60.0})
    assert abs(float(straddle[0]) - 0.32) < 0.01, straddle
    assert straddle[1] == "flag_disagreement"


def test_the_three_actions_follow_the_thresholds():
    assert frequency_coherence({"Q": 80.0, "A": 82.0, "S": 81.0})[1] == "merge"
    assert frequency_coherence({"Q": 40.0, "A": 60.0})[1] == "flag_disagreement"
    assert frequency_coherence({"Q": 50.0, "A": 100.0})[1] == "use_single_freq"


def test_a_caller_threshold_shifts_the_middle_band():
    assert frequency_coherence({"Q": 40.0, "A": 60.0}, 0.5)[1] == "use_single_freq"
    assert frequency_coherence({"Q": 40.0, "A": 60.0}, 0.0)[1] == "flag_disagreement"


def test_a_nan_value_poisons_the_coherence():
    assert frequency_coherence({"Q": 80.0, "A": float("nan")}) == (0.0, "use_single_freq")


def test_the_contract_refuses_a_body_that_ignores_the_direction_term():
    def magnitude_only(freq_scores: dict[str, float], threshold: float = 0.3):
        """The pre-contract shortcut: only the coefficient-of-variation term."""
        if len(freq_scores) < 2:
            return 1.0, "use_single_freq"
        values = list(freq_scores.values())
        cv = float(np.std(values)) / max(abs(float(np.mean(values))), 1e-6)
        coherence = max(0.0, 1.0 - cv)
        if coherence >= 0.7:
            return round(coherence, 3), "merge"
        if coherence >= threshold:
            return round(coherence, 3), "flag_disagreement"
        return round(coherence, 3), "use_single_freq"

    scores = {"Q": 40.0, "A": 60.0}
    try:
        COHERENCE_CONTRACT.check(magnitude_only)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the direction-blind body.
        pass
    else:
        raise AssertionError("the clause accepted a body that ignores the direction term")
    assert not _ensures_coherence((scores,), {}, magnitude_only(scores)), (
        "the clause accepted a merged 40/60 straddle"
    )
