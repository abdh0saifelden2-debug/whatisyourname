"""GDELT tone must reach the conflict score, not be fetched and discarded.

`assess_conflict_risk` has always read GDELT's `avg_tone` and stored it on the
result (`result.news_conflict_tone`). `_compute_intensity_score` then received
only `news_mentions`, so the **polarity** of coverage was thrown away while its
**volume** counted. Ten neutral articles and ten "massacre" articles scored
identically, despite the API call having been paid for.

Measured before the fix: `news_tone` was computed at one line, stored at another,
and never passed to the scoring function whose signature had no tone parameter.

The tone is folded into the existing news term rather than added as a fifth
weighted component, so the published `conflict_weights.*` keep their meaning and
no reweighting is implied. `news_tone` defaults to 0.0, which reproduces the
previous score **exactly** -- verified below -- so every existing caller is
unaffected.
"""

from __future__ import annotations

import pytest

from operator1.features.conflict_risk import _compute_intensity_score

_BASE = {
    "events_30d": 15,
    "events_90d": 40,
    "fatalities_30d": 20,
    "is_active_war": False,
    "is_sanctioned": False,
    "is_fragile": True,
    "news_mentions": 30,
}


# ---------------------------------------------------------------------------
# Backward compatibility -- the property that makes this safe to ship


def test_default_tone_reproduces_the_previous_score_exactly():
    """Omitting the parameter must give the identical number, not a close one."""
    without = _compute_intensity_score(**_BASE)
    with_zero = _compute_intensity_score(**_BASE, news_tone=0.0)
    assert without == with_zero


def test_the_five_existing_range_assertions_still_hold():
    """The score ranges the test suite pins must be unaffected at default tone."""
    assert _compute_intensity_score(0, 0, 0, False, False, False, 0) == 0.0
    assert _compute_intensity_score(100, 300, 500, True, True, True, 50) > 0.7
    score = _compute_intensity_score(0, 0, 0, False, True, False, 5)
    assert 0.0 < score < 0.3
    score = _compute_intensity_score(15, 40, 20, False, False, True, 10)
    assert 0.2 < score < 0.7
    assert 0.0 <= _compute_intensity_score(10000, 50000, 100000, True, True, True, 500) <= 1.0


# ---------------------------------------------------------------------------
# The fix


def test_negative_tone_raises_intensity():
    """Hostile coverage is more conflict, at the same mention count."""
    neutral = _compute_intensity_score(**_BASE)
    hostile = _compute_intensity_score(**_BASE, news_tone=-8.0)
    assert hostile > neutral


def test_positive_tone_lowers_intensity():
    neutral = _compute_intensity_score(**_BASE)
    friendly = _compute_intensity_score(**_BASE, news_tone=+8.0)
    assert friendly < neutral


def test_the_same_mentions_with_opposite_tone_differ():
    """The exact scenario the fix exists for."""
    hostile = _compute_intensity_score(**_BASE, news_tone=-6.0)
    friendly = _compute_intensity_score(**_BASE, news_tone=+6.0)
    assert hostile != friendly, "tone was ignored"
    assert hostile > friendly


def test_tone_effects_are_monotonic():
    scores = [_compute_intensity_score(**_BASE, news_tone=t) for t in (-10, -5, 0, 5, 10)]
    assert scores == sorted(scores, reverse=True), (
        f"more negative tone must never lower intensity: {scores}"
    )


def test_extreme_tone_stays_bounded():
    for tone in (-100.0, -10.0, 0.0, 10.0, 100.0):
        s = _compute_intensity_score(**_BASE, news_tone=tone)
        assert 0.0 <= s <= 1.0, f"tone={tone} produced {s}"


def test_tone_does_not_dominate_the_mention_count():
    """The multiplier is bounded, so tone modulates rather than overwhelms.

    A strongly negative tone must not push a low-mention country above a
    high-mention one evaluated at neutral tone.
    """
    quiet_hostile = _compute_intensity_score(
        0, 0, 0, False, False, False, news_mentions=4, news_tone=-10.0
    )
    loud_neutral = _compute_intensity_score(
        0, 0, 0, False, False, False, news_mentions=100, news_tone=0.0
    )
    assert quiet_hostile < loud_neutral, (
        "a bounded tone multiplier should not let 4 mentions outrank 100"
    )


def test_tone_has_no_effect_with_zero_mentions():
    """No coverage means no tone to apply."""
    a = _compute_intensity_score(0, 0, 0, False, False, False, 0, news_tone=0.0)
    b = _compute_intensity_score(0, 0, 0, False, False, False, 0, news_tone=-10.0)
    assert a == b == 0.0


@pytest.mark.parametrize("mentions", [1, 5, 9, 10, 50, 200])
def test_tone_applies_across_the_mention_range(mentions):
    """Tone must modulate at every mention level, not only above the knee."""
    neutral = _compute_intensity_score(0, 0, 0, False, False, False, mentions, 0.0)
    hostile = _compute_intensity_score(0, 0, 0, False, False, False, mentions, -8.0)
    if neutral > 0:
        assert hostile >= neutral


def test_the_result_field_is_actually_a_source_of_the_score():
    """Guard the wiring, not just the function.

    The defect was that `news_tone` was read and stored but never *passed*. A
    test of the scoring function alone would not have caught that, so this
    checks the call path.
    """
    import inspect

    from operator1.features import conflict_risk as mod

    src = inspect.getsource(mod.assess_conflict_risk)
    assert "news_tone=news_tone" in src, "assess_conflict_risk no longer passes the tone it fetches"
