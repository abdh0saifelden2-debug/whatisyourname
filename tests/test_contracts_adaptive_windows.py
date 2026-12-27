"""R331: ninety-sixth contract -- the filing-frequency-anchored windows, the staleness
threshold, the confidence half-life and the confidence blend.

The module docstring states the design: "1. **Filing-Frequency-Anchored Windows**
(Nyquist-Shannon): all rolling windows are integer multiples of the filing period. ...
6. **Filing-Period Confidence Decay**: interpolation confidence with exponential
half-life proportional to filing period. 7. **Filing-Frequency Staleness**: stale data
threshold proportional to the detected filing frequency."

Measured and pinned:

* `compute_adaptive_windows`: **every window is a multiple of the filing period** --
  quarterly (base 63) gives `short 21, medium 63, long 126, trend 252, transition 42`;
  semiannual (126) doubles them; annual (252) doubles again; `unknown` and any
  unrecognised string fall back to the quarterly base of 63. `short` and `transition`
  are floored (`max(base//3, 5)` and `max(base*2//3, 10)`), so the multiples hold with
  those floors;
* `compute_stale_threshold`: 120 / 210 / 400 for quarterly / semiannual / annual and
  **180 for anything else** (including `unknown`);
* `compute_confidence_halflife`: `max(5.0, base / 4)` -- 15.75 / 31.5 / 63.0, and the
  **quarterly value for an unrecognised string** (the `_FILING_PERIODS` default);
* `blend_by_confidence`: the weighted average with the confidences normalised; **all-zero
  confidences fall back to the simple mean** (11.0 for 10 and 12); a **length mismatch
  falls back to the mean**; **NaN estimates are dropped**; an empty list or all-NaN
  returns **NaN**.

**The discriminating case is the fallback for zero confidence.** The docstring says
"Falls back to simple mean if all confidences are zero" -- a body that divided by the
total confidence unconditionally would return NaN (or raise) for `[10, 12]` with `[0,
0]`, and a body that returned the first estimate would return 10.0. The clause pins the
mean.

NOT pinned here: the specific multiples (a modelling choice, documented in the code) and
`compute_nn_hyperparams`' scaling constants (Kaplan et al.), which are recorded in the
ledger's model-quality notes.
"""

from __future__ import annotations

import math

from operator1.analysis.adaptive_windows import (
    _FILING_PERIODS,
    blend_by_confidence,
    compute_adaptive_windows,
    compute_confidence_halflife,
    compute_stale_threshold,
)
from operator1.contracts import Contract, ContractViolation

_FREQS = ("quarterly", "semiannual", "annual", "unknown", "nonsense")


def _ensures_windows(args, _kwargs, result) -> bool:
    freq = args[0] if args else "quarterly"
    if not hasattr(result, "filing_period"):
        return False
    base = _FILING_PERIODS.get(freq, 63)
    if result.filing_period != base:
        return False
    # THE RULE: the medium window IS one filing period and the longer ones are multiples
    if result.medium != base:
        return False
    if result.long != base * 2 or result.trend != base * 4:
        return False
    # the floored ones stay at their documented floors
    if result.short != max(base // 3, 5) or result.transition != max(base * 2 // 3, 10):
        return False
    return result.filing_frequency == freq


def _ensures_stale(args, _kwargs, result) -> bool:
    freq = args[0] if args else "quarterly"
    if not isinstance(result, int):
        return False
    expected = {"quarterly": 120, "semiannual": 210, "annual": 400}.get(freq, 180)
    return result == expected


def _ensures_halflife(args, _kwargs, result) -> bool:
    freq = args[0] if args else "quarterly"
    if not isinstance(result, float):
        return False
    base = _FILING_PERIODS.get(freq, 63)
    return abs(result - max(5.0, base / 4.0)) < 1e-9


def _ensures_blend(args, _kwargs, result) -> bool:
    estimates = args[0]
    confidences = args[1]
    if not isinstance(result, float):
        return False
    if not estimates or not confidences:
        return math.isnan(result)
    if len(estimates) != len(confidences):
        return abs(result - sum(estimates) / len(estimates)) < 1e-9
    valid = [
        (e, c)
        for e, c in zip(estimates, confidences, strict=True)
        if not (isinstance(e, float) and math.isnan(e))
    ]
    if not valid:
        return math.isnan(result)
    total = sum(c for _, c in valid)
    # THE RULE: zero total confidence falls back to the SIMPLE MEAN
    if total < 1e-10:
        return abs(result - sum(e for e, _ in valid) / len(valid)) < 1e-9
    weighted = sum(e * c for e, c in valid) / total
    return abs(result - weighted) < 1e-9


WINDOWS_CONTRACT = Contract(
    name="compute_adaptive_windows",
    requires=None,
    ensures=_ensures_windows,
    cases=tuple((f,) for f in _FREQS),
)
STALE_CONTRACT = Contract(
    name="compute_stale_threshold",
    requires=None,
    ensures=_ensures_stale,
    cases=tuple((f,) for f in _FREQS),
)
HALFLIFE_CONTRACT = Contract(
    name="compute_confidence_halflife",
    requires=None,
    ensures=_ensures_halflife,
    cases=tuple((f,) for f in _FREQS),
)
BLEND_CONTRACT = Contract(
    name="blend_by_confidence",
    requires=None,
    ensures=_ensures_blend,
    cases=(
        ([10.0, 12.0], [0.8, 0.2]),
        ([10.0, 12.0], [0.0, 0.0]),
        ([10.0, 12.0], [0.5]),
        ([float("nan"), 12.0], [0.5, 0.5]),
        ([float("nan")], [0.5]),
        ([], []),
        ([7.0], [0.3]),
    ),
)


def test_the_four_contracts_hold():
    assert WINDOWS_CONTRACT.check(compute_adaptive_windows) == len(_FREQS)
    assert STALE_CONTRACT.check(compute_stale_threshold) == len(_FREQS)
    assert HALFLIFE_CONTRACT.check(compute_confidence_halflife) == len(_FREQS)
    assert BLEND_CONTRACT.check(blend_by_confidence) == 7


def test_every_window_is_a_multiple_of_the_filing_period():
    quarterly = compute_adaptive_windows("quarterly")
    assert (quarterly.medium, quarterly.long, quarterly.trend) == (63, 126, 252)
    assert (quarterly.short, quarterly.transition) == (21, 42)
    semiannual = compute_adaptive_windows("semiannual")
    assert (semiannual.medium, semiannual.long, semiannual.trend) == (126, 252, 504)
    annual = compute_adaptive_windows("annual")
    assert (annual.medium, annual.long, annual.trend) == (252, 504, 1008)
    # an unrecognised frequency falls back to the quarterly base
    assert compute_adaptive_windows("nonsense").filing_period == 63
    assert compute_adaptive_windows("unknown").filing_period == 63


def test_the_stale_threshold_bands_and_the_default():
    assert compute_stale_threshold("quarterly") == 120
    assert compute_stale_threshold("semiannual") == 210
    assert compute_stale_threshold("annual") == 400
    assert compute_stale_threshold("unknown") == 180
    assert compute_stale_threshold("nonsense") == 180


def test_the_half_life_is_a_quarter_of_the_filing_period():
    assert compute_confidence_halflife("quarterly") == 15.75
    assert compute_confidence_halflife("semiannual") == 31.5
    assert compute_confidence_halflife("annual") == 63.0
    assert compute_confidence_halflife("nonsense") == 15.75


def test_the_blend_weights_by_confidence():
    assert abs(blend_by_confidence([10.0, 12.0], [0.8, 0.2]) - 10.4) < 1e-9
    assert abs(blend_by_confidence([10.0, 20.0], [0.5, 0.5]) - 15.0) < 1e-9
    assert blend_by_confidence([7.0], [0.3]) == 7.0


def test_zero_confidence_falls_back_to_the_simple_mean():
    """The discriminating rule: the documented fallback, not NaN and not the first value."""
    got = blend_by_confidence([10.0, 12.0], [0.0, 0.0])
    assert abs(got - 11.0) < 1e-9, got
    assert math.isnan(blend_by_confidence([], []))
    assert math.isnan(blend_by_confidence([10.0], []))
    assert math.isnan(blend_by_confidence([float("nan")], [0.5]))


def test_a_length_mismatch_and_nan_estimates_are_handled():
    assert abs(blend_by_confidence([10.0, 12.0], [0.5]) - 11.0) < 1e-9
    assert abs(blend_by_confidence([float("nan"), 12.0], [0.5, 0.5]) - 12.0) < 1e-9


def test_the_contract_refuses_a_body_that_returns_nan_for_zero_confidence():
    def divides_unconditionally(estimates, confidences) -> float:
        """The pre-contract shortcut: `sum(e*c) / sum(c)` with no zero guard."""
        if not estimates or not confidences or len(estimates) != len(confidences):
            return float("nan")
        total = sum(confidences)
        if total == 0:
            return float("nan")
        return sum(e * c for e, c in zip(estimates, confidences, strict=True)) / total

    try:
        BLEND_CONTRACT.check(divides_unconditionally)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the NaN-for-zero-confidence body.
        pass
    else:
        raise AssertionError("the clause accepted NaN where the mean fallback is documented")
    assert not _ensures_blend(
        ([10.0, 12.0], [0.0, 0.0]), {}, divides_unconditionally([10.0, 12.0], [0.0, 0.0])
    ), "the clause accepted NaN for zero total confidence"
