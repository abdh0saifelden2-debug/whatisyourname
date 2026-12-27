"""Conflict intensity must not be fully compensatory across its components.

The score combined four components with a plain weighted **arithmetic** mean:

    0.40*event + 0.20*fatality + 0.25*flag + 0.15*news

An arithmetic mean is *fully compensatory*: a large value in one component
cancels a zero in another. The pathological case is a country that is sanctioned
but otherwise quiet -- no events, no fatalities, no coverage. It scored 0.0875,
which reads like a mild conflict on the same scale that puts an active war at
0.85. For an index of *conflict intensity* that is the wrong shape: a severe
single dimension should register on its own rather than being averaged away by
three quiet ones.

INFORM and comparable indices use a **geometric** mean for exactly this reason.
The literal product form is unusable here, though, because any zero component
collapses the whole product to zero -- which fails the pre-existing assertion
that a sanctioned-only country scores strictly above zero.

So the four components are combined with a weighted **power mean**:

    (sum w_i * x_i**p) ** (1/p)

  - p = 1  -> the arithmetic mean (the previous behaviour, one config value away)
  - p < 1  -> non-compensatory; p -> 0 approaches the geometric mean
  - a zero contributes `w * 0**p = 0` to the *sum*, so it pulls the score down
    without annihilating it -- the sanctioned-only case stays above zero

Measured, p = 0.5 (the shipped default) against the arithmetic mean:

  fixture            before(p=1)   after(p=0.5)   delta
  peaceful               0.000         0.000      +0.000
  active_war             0.847         0.835      -0.012
  sanctioned_only        0.087         0.035      -0.052
  fragile_events         0.358         0.310      -0.048
  bounded                0.999         0.999      +0.000

Every existing range assertion still holds. The sanctioned-only drop from 0.087
to 0.035 is the change working as intended, not a side effect.

The power-mean inequality for 0 < p < 1 gives `power_mean <= arithmetic_mean`
for non-negative inputs, so this change can only ever *lower* a score, never
raise one. The consequence for the survival threshold is therefore one-directional
and safe, and is measured below rather than assumed.
"""

from __future__ import annotations

import math

import pytest

import operator1.features.conflict_risk as cr
from operator1.features.conflict_risk import _compute_intensity_score, _power_mean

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

_FIXTURES = {
    "peaceful": _PEACEFUL,
    "active_war": _ACTIVE_WAR,
    "sanctioned_only": _SANCTIONED_ONLY,
    "fragile_events": _FRAGILE_EVENTS,
    "bounded": _BOUNDED,
}


@pytest.fixture
def set_power(monkeypatch):
    """Force the aggregation exponent, passing every other config key through."""

    def _apply(p):
        real = cr.get_weight

        def fake(path, default=None):
            if path == "conflict_weights.power":
                return p
            return real(path, default)

        monkeypatch.setattr(cr, "get_weight", fake)

    return _apply


def _geometric_product_form(values, weights):
    """The literal product form of the geometric mean, for the negative control."""
    total = sum(weights)
    product = 1.0
    for x, w in zip(values, weights, strict=False):
        product *= x ** (w / total)
    return product


# ---------------------------------------------------------------------------
# The knob restores the previous behaviour exactly


def test_p_equals_one_is_the_arithmetic_mean(set_power):
    """p = 1 must reproduce the pre-F7 numbers, so the change is reversible."""
    set_power(1.0)
    assert _compute_intensity_score(**_PEACEFUL) == 0.0
    assert _compute_intensity_score(**_ACTIVE_WAR) == pytest.approx(0.847, abs=0.001)
    assert _compute_intensity_score(**_SANCTIONED_ONLY) == pytest.approx(0.087, abs=0.001)
    assert _compute_intensity_score(**_FRAGILE_EVENTS) == pytest.approx(
        0.348, abs=0.001
    )  # was 0.358 before the R183 event-curve fix
    assert _compute_intensity_score(**_BOUNDED) == pytest.approx(0.999, abs=0.001)


def test_the_named_weights_are_unchanged():
    """This is an aggregation change, not a reweighting."""
    assert cr.get_weight("conflict_weights.event_score") == pytest.approx(0.40)
    assert cr.get_weight("conflict_weights.fatality_score") == pytest.approx(0.20)
    assert cr.get_weight("conflict_weights.flag_score") == pytest.approx(0.25)
    assert cr.get_weight("conflict_weights.news_score") == pytest.approx(0.15)


def test_the_shipped_default_is_non_compensatory():
    """The config value in force must actually be below 1."""
    assert float(cr.get_weight("conflict_weights.power", 0.5)) < 1.0


# ---------------------------------------------------------------------------
# The re-measured values at the default


def test_recorded_values_at_the_default_power():
    assert _compute_intensity_score(**_PEACEFUL) == 0.0
    assert _compute_intensity_score(**_ACTIVE_WAR) == pytest.approx(0.835, abs=0.002)
    assert _compute_intensity_score(**_SANCTIONED_ONLY) == pytest.approx(0.035, abs=0.002)
    assert _compute_intensity_score(**_FRAGILE_EVENTS) == pytest.approx(
        0.303, abs=0.002
    )  # was 0.310 before the R183 event-curve fix
    assert _compute_intensity_score(**_BOUNDED) == pytest.approx(0.999, abs=0.001)


def test_the_five_existing_ranges_still_hold():
    assert _compute_intensity_score(**_PEACEFUL) == 0.0
    assert _compute_intensity_score(**_ACTIVE_WAR) > 0.7
    assert 0.0 < _compute_intensity_score(**_SANCTIONED_ONLY) < 0.3
    assert 0.2 < _compute_intensity_score(**_FRAGILE_EVENTS) < 0.7
    assert 0.0 <= _compute_intensity_score(**_BOUNDED) <= 1.0


def test_the_sanctioned_only_country_stays_strictly_positive():
    """The exact case a literal geometric mean would have destroyed."""
    assert _compute_intensity_score(**_SANCTIONED_ONLY) > 0.0


def test_the_gate_margin_widened_or_held():
    """active_war must clear the 0.7 survival threshold with room to spare."""
    assert _compute_intensity_score(**_ACTIVE_WAR) > 0.7 + 0.1


# ---------------------------------------------------------------------------
# Non-compensability -- the reason for the change


def test_one_severe_dimension_is_not_averaged_away():
    """The pathological shape: one maxed component, the rest zero.

    Arithmetic gives 0.40 here; a non-compensatory mean must sit well below that,
    because three of the four dimensions carry no signal at all.
    """
    values = [1.0, 0.0, 0.0, 0.0]
    weights = [0.4, 0.2, 0.25, 0.15]
    arithmetic = sum(w * x for w, x in zip(weights, values, strict=False))
    powered = _power_mean(values, weights, 0.5)
    assert powered < arithmetic
    assert powered == pytest.approx(arithmetic**2, abs=1e-12)


def test_a_lone_sanction_no_longer_reads_like_a_mild_conflict(set_power):
    set_power(1.0)
    arithmetic = _compute_intensity_score(**_SANCTIONED_ONLY)
    set_power(0.5)
    powered = _compute_intensity_score(**_SANCTIONED_ONLY)
    assert powered < arithmetic, "the arithmetic mean is still fully compensatory"


# ---------------------------------------------------------------------------
# The properties the aggregation must hold, tested on the helper


def test_p_one_equals_the_arithmetic_mean_on_the_helper():
    values, weights = [0.2, 0.7, 0.0, 1.0], [0.4, 0.2, 0.25, 0.15]
    expected = sum(w * x for w, x in zip(weights, values, strict=False))
    assert _power_mean(values, weights, 1.0) == pytest.approx(expected)


def test_all_equal_components_return_that_value_whatever_p():
    """Idempotence: a mean of identical values is that value, for any exponent."""
    for p in (1.0, 0.5, 0.2):
        assert _power_mean([0.3, 0.3, 0.3, 0.3], [0.4, 0.2, 0.25, 0.15], p) == pytest.approx(0.3)


def test_monotonic_in_every_component():
    weights = [0.4, 0.2, 0.25, 0.15]
    base = [0.2, 0.4, 0.1, 0.3]
    for i in range(4):
        raised = list(base)
        raised[i] += 0.3
        assert _power_mean(raised, weights, 0.5) >= _power_mean(base, weights, 0.5)


def test_power_mean_never_exceeds_the_arithmetic_mean_for_p_below_one():
    """The power-mean inequality; this is what makes the threshold ripple safe."""
    weights = [0.4, 0.2, 0.25, 0.15]
    for values in ([1, 0, 0, 0], [0.5, 0.5, 0.5, 0.5], [0.9, 0.1, 0.4, 0.0], [0.3, 0, 0.7, 0.2]):
        arithmetic = sum(w * x for w, x in zip(weights, values, strict=False))
        for p in (0.8, 0.5, 0.3, 0.1):
            assert _power_mean(values, weights, p) <= arithmetic + 1e-12


def test_result_is_bounded_by_the_component_range():
    weights = [0.4, 0.2, 0.25, 0.15]
    values = [0.1, 0.9, 0.4, 0.6]
    got = _power_mean(values, weights, 0.5)
    assert min(values) <= got <= max(values)


def test_approaches_the_geometric_mean_as_p_goes_to_zero():
    values, weights = [0.4, 0.1, 0.9, 0.25], [0.4, 0.2, 0.25, 0.15]
    geometric = _geometric_product_form(values, weights)
    assert _power_mean(values, weights, 1e-4) == pytest.approx(geometric, rel=1e-3)


# ---------------------------------------------------------------------------
# Degenerate inputs must return a number, never raise


def test_empty_input_is_zero():
    assert _power_mean([], [], 0.5) == 0.0


def test_zero_total_weight_is_zero():
    assert _power_mean([0.5, 0.5], [0.0, 0.0], 0.5) == 0.0


@pytest.mark.parametrize("bad_p", [0.0, -1.0, float("nan"), float("inf")])
def test_a_non_positive_or_non_finite_exponent_falls_back(bad_p):
    """A misconfigured exponent must degrade to the arithmetic mean, not raise."""
    values, weights = [0.2, 0.8], [0.5, 0.5]
    assert _power_mean(values, weights, bad_p) == pytest.approx(0.5)


def test_weights_are_normalised():
    """Scaling every weight by a constant must not change the result."""
    values = [0.3, 0.6, 0.2, 0.5]
    base = _power_mean(values, [0.4, 0.2, 0.25, 0.15], 0.5)
    scaled = _power_mean(values, [4.0, 2.0, 2.5, 1.5], 0.5)
    assert base == pytest.approx(scaled)


# ---------------------------------------------------------------------------
# Negative controls -- prove the fix is not vacuous


def test_negative_control_the_literal_geometric_mean_would_zero_the_case():
    """The rejected alternative, demonstrated on the real component shape.

    Sanctioned-only: flag = 0.2 and news = 0.25 are non-zero, but event and
    fatality are exactly 0. In the literal geometric product form those zeros
    annihilate the result, which is why it cannot be used.
    """
    values, weights = [0.0, 0.0, 0.2, 0.25], [0.4, 0.2, 0.25, 0.15]
    assert _geometric_product_form(values, weights) == 0.0
    assert _power_mean(values, weights, 0.5) > 0.0


def test_negative_control_the_arithmetic_mean_was_fully_compensatory():
    """Show the old aggregation *did* let a zero be fully offset."""
    weights = [0.4, 0.2, 0.25, 0.15]
    maxed_one = _power_mean([1, 0, 0, 0], weights, 1.0)
    assert maxed_one == pytest.approx(0.4), "the arithmetic mean is non-compensatory?"


# ---------------------------------------------------------------------------
# The survival threshold -- measured, not assumed


def test_survival_threshold_crossings_cannot_increase(set_power):
    """F7 changes the column feeding `survival_thresholds.conflict_intensity`.

    Because `power_mean <= arithmetic_mean` for p < 1, a score can only fall, so
    the set of fixtures above the threshold can only shrink. Recorded explicitly.
    """
    threshold = float(cr.get_weight("survival_thresholds.conflict_intensity", 0.70))

    set_power(1.0)
    before = {n: _compute_intensity_score(**kw) for n, kw in _FIXTURES.items()}
    set_power(0.5)
    after = {n: _compute_intensity_score(**kw) for n, kw in _FIXTURES.items()}

    crossed_before = {n for n, v in before.items() if v > threshold}
    crossed_after = {n for n, v in after.items() if v > threshold}

    assert crossed_after <= crossed_before, (
        f"F7 moved fixtures across the threshold: {crossed_before} -> {crossed_after}"
    )
    # Recorded: active_war and bounded cross, both before and after -- no fixture
    # changed side, so the survival path sees the same set.
    assert crossed_before == {"active_war", "bounded"}
    assert crossed_after == crossed_before


def test_no_fixture_sits_uncomfortably_close_to_the_threshold():
    """A margin check: a fixture right on 0.7 would make the ripple fragile."""
    threshold = float(cr.get_weight("survival_thresholds.conflict_intensity", 0.70))
    for name, kw in _FIXTURES.items():
        v = _compute_intensity_score(**kw)
        assert abs(v - threshold) > 0.02 or v == 0.0, f"{name}={v} hugs the {threshold} threshold"


def test_the_power_mean_matches_a_direct_computation():
    """Guard against the exponent being applied in the wrong place.

    Recomputed from the definition on hand-built components, independent of the
    production call path.
    """
    values, weights, p = [0.4, 0.2, 0.6, 0.3], [0.4, 0.2, 0.25, 0.15], 0.5
    total_w = sum(weights)
    expected = (sum(w * x**p for w, x in zip(weights, values, strict=False)) / total_w) ** (1 / p)
    assert _power_mean(values, weights, p) == pytest.approx(expected)
    assert math.isfinite(expected)
