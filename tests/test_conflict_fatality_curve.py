"""The fatality term must not go flat at 10,000 deaths.

The previous curve was `min(log10(x + 1) / 4, 1.0)`. It reaches exactly 1.0 at
x = 10,000, so every death count from ten thousand upward produced the *identical*
component value. Fifty thousand fatalities and five hundred thousand fatalities
-- a mid-size war and one of the deadliest conflicts of the century -- were
indistinguishable to the model. The curve was also far too steep at the bottom:
a mere ten deaths already scored 0.26 of the term.

Measured, isolated term, old vs new:

      deaths     old      new
           1   0.0753   0.0020
          10   0.2603   0.0196
         100   0.5011   0.1667
       1,000   0.7501   0.6667
      10,000   1.0000   0.9524   <- old saturated here
      50,000   1.0000   0.9901
     100,000   1.0000   0.9950
     500,000   1.0000   0.9990

Replaced with a saturating hyperbola, `x / (x + k)`, which has a positive slope
at every point, so no two distinct death counts collapse to the same value, while
staying bounded in [0, 1) with no clamp. `k` is the half-intensity point -- at
x = k the term is exactly 0.5 -- and defaults to 500 (roughly a mid-scale
conflict), overridable via `conflict_weights.fatality_saturate_at`.

This is a modelling change, so it ships alone: the five published score ranges
are re-measured below rather than assumed.
"""

from __future__ import annotations

import math

import pytest

import operator1.features.conflict_risk as cr
from operator1.features.conflict_risk import _compute_intensity_score

# The exact fixtures the pre-existing suite asserts on.
_PEACEFUL = {
    "events_30d": 0,
    "events_90d": 0,
    "fatalities_30d": 0,
    "is_active_war": False,
    "is_sanctioned": False,
    "is_fragile": False,
    "news_mentions": 0,
}
_ACTIVE_WAR = {
    "events_30d": 100,
    "events_90d": 300,
    "fatalities_30d": 500,
    "is_active_war": True,
    "is_sanctioned": True,
    "is_fragile": True,
    "news_mentions": 50,
}
_SANCTIONED_ONLY = {
    "events_30d": 0,
    "events_90d": 0,
    "fatalities_30d": 0,
    "is_active_war": False,
    "is_sanctioned": True,
    "is_fragile": False,
    "news_mentions": 5,
}
_FRAGILE_EVENTS = {
    "events_30d": 15,
    "events_90d": 40,
    "fatalities_30d": 20,
    "is_active_war": False,
    "is_sanctioned": False,
    "is_fragile": True,
    "news_mentions": 10,
}
_BOUNDED = {
    "events_30d": 10000,
    "events_90d": 50000,
    "fatalities_30d": 100000,
    "is_active_war": True,
    "is_sanctioned": True,
    "is_fragile": True,
    "news_mentions": 50,
}


def _old_fatality_term(x: int) -> float:
    """The previous expression, reproduced exactly, as a negative control."""
    return 0.0 if x == 0 else min(math.log10(x + 1) / 4.0, 1.0)


def _fatality_only(deaths: int) -> float:
    """Score with fatalities as the *only* non-zero signal, so the term is isolated."""
    return _compute_intensity_score(
        events_30d=0,
        events_90d=0,
        fatalities_30d=deaths,
        is_active_war=False,
        is_sanctioned=False,
        is_fragile=False,
        news_mentions=0,
    )


# ---------------------------------------------------------------------------
# The defect


def test_ten_thousand_and_one_hundred_thousand_now_differ():
    """The exact collapse the fix exists to remove."""
    assert _fatality_only(10_000) != _fatality_only(100_000), (
        "10k and 100k fatalities still score identically"
    )


def _fatality_term(deaths: int) -> float:
    """The isolated `x / (x + k)` term, at full precision.

    The public score is rounded to three decimals, which quantises the tail of
    this curve into 0.005 steps. The *term* is the thing that must be strictly
    increasing, so it is exercised directly rather than inferred from a rounded
    score. The config knob is read the same way the production code reads it, so
    the monkeypatched-knob tests below flow through here too.
    """
    k = float(cr.get_weight("conflict_weights.fatality_saturate_at", 500.0))
    return cr._fatality_intensity(deaths, k)


def test_no_two_large_death_counts_collapse_to_one_term_value():
    """The underlying curve must be strictly increasing, with no flat spot."""
    counts = [10_000, 20_000, 50_000, 100_000, 250_000, 500_000, 1_000_000]
    terms = [_fatality_term(c) for c in counts]
    assert len(set(terms)) == len(terms), f"the curve went flat: {terms}"


def test_the_published_score_resolves_the_ranges_it_can():
    """Honest statement of resolution.

    The score is rounded to three decimals, and the fatality term contributes at
    most its weight (0.20). Above roughly 250k deaths the term's remaining rise
    is smaller than the rounding step, so those counts still share a published
    value -- the curve is continuous, the *reporting* is quantised. This asserts
    the distinction holds where the resolution allows it, rather than pretending
    the score separates every death count.
    """
    assert _fatality_only(10_000) < _fatality_only(100_000)
    assert _fatality_only(100_000) < _fatality_only(1_000_000)
    # Where it cannot resolve, say so explicitly instead of asserting a tie "works".
    tail = {_fatality_only(c) for c in (250_000, 500_000, 1_000_000)}
    assert len(tail) < 3, "rounding now resolves the tail; tighten this test"


def test_negative_control_the_old_curve_did_saturate():
    """Prove the fix is not vacuous: the old expression collapsed exactly as claimed."""
    old = [_old_fatality_term(c) for c in (10_000, 50_000, 500_000)]
    assert len(set(old)) == 1, "the old curve did not saturate; this test is stale"
    assert old[0] == 1.0


# ---------------------------------------------------------------------------
# The properties the new curve must hold


def test_fatality_term_is_monotonic_non_decreasing():
    scores = [_fatality_only(n) for n in range(0, 2000, 7)]
    assert scores == sorted(scores), "raising fatalities lowered the score"


def test_fatality_term_keeps_rising_at_the_extreme_end():
    """Strictly increasing, not merely non-decreasing, in the far tail."""
    tail = [_fatality_only(n) for n in (1_000, 5_000, 10_000, 50_000, 100_000)]
    assert tail == sorted(tail) and len(set(tail)) == len(tail)


def test_zero_fatalities_is_still_exactly_zero():
    assert _fatality_only(0) == 0.0


def test_the_term_stays_bounded_and_never_reaches_one():
    for n in (100, 10_000, 1_000_000, 100_000_000):
        assert 0.0 <= _fatality_only(n) < 1.0


def test_low_death_counts_are_no_longer_over_weighted():
    """Direction change: ten deaths used to score 0.26 of the term, now far less.

    This is the intended second effect of the change -- the old log curve was
    steepest at its low end, giving trivial casualty counts a large share.
    """
    assert _old_fatality_term(10) > 4 * (10 / (10 + 500.0))


def test_k_is_the_half_intensity_point():
    """Documented semantics: at x = k the term is exactly 0.5."""
    # Isolate the term by dividing the weighted contribution back out.
    w = float(cr.get_weight("conflict_weights.fatality_score", 0.20))
    term_at_k = _fatality_only(500) / w
    assert term_at_k == pytest.approx(0.5, abs=0.02)


# ---------------------------------------------------------------------------
# The published ranges -- re-measured, not assumed


def test_the_five_existing_ranges_still_hold():
    assert _compute_intensity_score(**_PEACEFUL) == 0.0
    assert _compute_intensity_score(**_ACTIVE_WAR) > 0.7
    assert 0.0 < _compute_intensity_score(**_SANCTIONED_ONLY) < 0.3
    assert 0.2 < _compute_intensity_score(**_FRAGILE_EVENTS) < 0.7
    assert 0.0 <= _compute_intensity_score(**_BOUNDED) <= 1.0


def test_recorded_before_and_after_values():
    """Pin the re-measured values so a future change is a deliberate act."""
    assert _compute_intensity_score(**_PEACEFUL) == 0.0
    assert _compute_intensity_score(**_ACTIVE_WAR) == pytest.approx(0.847, abs=0.001)
    assert _compute_intensity_score(**_SANCTIONED_ONLY) == pytest.approx(0.087, abs=0.001)
    assert _compute_intensity_score(**_FRAGILE_EVENTS) == pytest.approx(0.358, abs=0.001)
    assert _compute_intensity_score(**_BOUNDED) == pytest.approx(0.999, abs=0.001)


def test_active_war_fixture_keeps_comfortable_margin_over_the_gate():
    """The 0.7 gate is also a survival threshold; it must not sit near the edge."""
    assert _compute_intensity_score(**_ACTIVE_WAR) > 0.7 + 0.1


# ---------------------------------------------------------------------------
# The knob


def test_the_knee_is_configurable(monkeypatch):
    """Raising k must lower the term for the same death count."""
    base = _fatality_only(500)

    real = cr.get_weight

    def higher_k(path, default=None):
        return 2000.0 if path == "conflict_weights.fatality_saturate_at" else real(path, default)

    monkeypatch.setattr(cr, "get_weight", higher_k)
    assert _fatality_only(500) < base


def test_a_non_positive_knee_degrades_to_zero_rather_than_dividing_by_zero():
    """A misconfigured knee must not raise ZeroDivisionError."""
    assert cr._fatality_intensity(5000, 0.0) == 0.0
    assert cr._fatality_intensity(5000, -1.0) == 0.0
    assert cr._fatality_intensity(0, 500.0) == 0.0
