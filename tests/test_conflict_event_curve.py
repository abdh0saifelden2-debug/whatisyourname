"""The conflict event-score curve was NOT monotonic: 49 events scored above 50 (R183).

`_compute_intensity_score` builds `event_score` from a piecewise ramp whose own comment
names the anchors:

    0 events = 0,  10+ = 0.5,  50+ = 0.8,  200+ = 1.0

The middle piece was `0.5 + (events_30d - 10) / 80.0`. The ramp has to span the 40
events between its anchors (0.5 at 10 -> 0.8 at 50), i.e. slope 0.3/40 = 0.0075, but
1/80 gave slope 0.0125. Measured on the function:

    events_30d=40 -> event_score 0.875
    events_30d=49 -> event_score 0.9875   <- nearly saturated
    events_30d=50 -> event_score 0.8000   <- DROPS back to the documented anchor
    events_30d=51 -> event_score 0.8013

so the published intensity FELL as the event count rose (0.219 at 49 events, 0.177 at
50). Fixed to `0.5 + (events_30d - 10) * 0.3 / 40.0`, which hits both anchors and is
monotonic. The two recorded fixture values in `test_conflict_aggregation.py` moved with
it (`_FRAGILE_EVENTS` has 15 events, inside the corrected span): 0.358 -> 0.348 at
p=1 and 0.310 -> 0.303 at the default p=0.5.
"""

from __future__ import annotations

import pytest

from operator1.features.conflict_risk import _compute_intensity_score


def _score(events_30d: int) -> float:
    """Isolate the event dimension: no fatalities, no flags, no news."""
    return _compute_intensity_score(
        events_30d=events_30d,
        events_90d=0,
        fatalities_30d=0,
        is_active_war=False,
        is_sanctioned=False,
        is_fragile=False,
        news_mentions=0,
        ucdp_data_available=True,
        gdelt_data_available=False,
    )


def test_the_published_score_never_falls_as_events_rise():
    """THE DEFECT: at 49 events the score was 0.219 and at 50 it was 0.177."""
    scores = [_score(n) for n in range(121)]
    for i in range(len(scores) - 1):
        assert scores[i] <= scores[i + 1], (
            f"score fell between events_30d={i} ({scores[i]}) and {i + 1} ({scores[i + 1]}) "
            "-- the event ramp overshoots and resets at the next anchor"
        )


#: The published score is NOT the raw event term. With UCDP available and GDELT not, the
#: components are `[event_score, fatality_score, flag_score]` (0, 0 for the last two here)
#: over weights `[0.40, 0.20, 0.25]`, total 0.85. With p=0.5 the power mean is
#: `((0.40 * event_score**0.5) / 0.85) ** 2` = `(0.40/0.85)**2 * event_score`. Measured:
#: 0.2215 at 200 events (event term 1.0), 0.111 at 10 events (event term 0.5). Assertions
#: therefore compare through this factor: the raw event term is never directly observable.
_K = (0.40 / 0.85) ** 2


def test_the_two_anchors_are_exact():
    """0.5 at 10 events and 0.8 at 50 are what the ramp's comment promises."""
    assert _score(10) == pytest.approx(_K * 0.5, abs=0.002)
    assert _score(50) == pytest.approx(_K * 0.8, abs=0.002)


def test_the_old_cliff_values_are_gone():
    """Pinned to the measured pre-fix numbers so a regression is obvious."""
    assert _score(49) < _score(50), "49 events must not score above 50"
    assert _score(49) == pytest.approx(_K * 0.7925, abs=0.002), (
        "the 49-event point is the one the old ramp pushed to 0.9875 (published 0.219)"
    )


def test_the_top_of_the_scale_still_reaches_one():
    """200+ events saturate the event term at 1.0, so the published score tops at _K."""
    assert _score(200) == pytest.approx(_K, abs=0.002)
    assert _score(500) == pytest.approx(_K, abs=0.002)


# ---------------------------------------------------------------------------
# R184: a `hasattr` branch that could never be true
# ---------------------------------------------------------------------------


def test_the_geo_term_reads_only_a_field_the_result_actually_has():
    """`supply_chain_risk_score` is NOT a field of ConflictRiskResult.

    The geo component used to start with `if hasattr(conflict_result,
    "supply_chain_risk_score")`, which is always False: `dataclasses.fields()` lists
    20 fields and that is not one of them, and the call site passes the object
    `assess_conflict_risk` returns. So the branch was a decoy -- it read like a data
    path and never ran. This test fails if such a branch is reintroduced.
    """
    import dataclasses

    from operator1.features.conflict_risk import ConflictRiskResult

    names = {f.name for f in dataclasses.fields(ConflictRiskResult)}
    assert "supply_chain_risk_score" not in names, (
        "the field now exists -- re-measure R184 and wire the branch deliberately"
    )


def test_the_dead_hasattr_branch_is_gone_from_the_source():
    """Source-shape guard: the `hasattr(..., "supply_chain_risk_score")` branch is absent.

    Behaviour alone cannot catch this (the branch is always false, so the score is the
    same with or without it) -- that is exactly why it survived. Asserted on the AST of
    the function so a reintroduced decoy fails here.
    """
    import ast
    import pathlib

    src = (
        pathlib.Path(__file__).resolve().parents[1] / "operator1" / "features" / "conflict_risk.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "compute_supply_chain_stress":
            calls = [
                ast.unparse(n)
                for n in ast.walk(node)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
            ]
            dead = [c for c in calls if "supply_chain_risk_score" in c]
            assert not dead, f"the dead hasattr/getattr branch is back: {dead}"


def test_the_geo_term_is_the_intensity_fallback():
    """Measured: intensity 0.9 -> geo 0.45 (0.5 * intensity), the only geo term left."""
    from operator1.features.conflict_risk import (
        ConflictRiskResult,
        compute_supply_chain_stress,
    )

    out = compute_supply_chain_stress(
        conflict_result=ConflictRiskResult(country_iso2="UA", conflict_intensity_score=0.9)
    )
    assert out["supply_chain_stress_score"] == pytest.approx(0.45, abs=0.001)
    assert any("geopolitical_risk" in s for s in out["stress_sources"])


# ---------------------------------------------------------------------------
# R185: the exposure function documented 0-1 and could return 1.8
# ---------------------------------------------------------------------------


def test_the_product_weighted_exposure_stays_in_the_documented_range():
    """`compute_product_weighted_conflict_exposure` says it returns 0-1; it did not clamp.

    Measured before the clamp: shares summing to 2 with exposure 1.0 returned 1.8, and an
    exposure of 1.5 returned 1.35. Neither input is validated. Well-formed inputs are
    unchanged by the clamp (0.54 and 0.9).
    """
    from operator1.features.conflict_risk import (
        ConflictRiskResult,
    )
    from operator1.features.conflict_risk import (
        compute_product_weighted_conflict_exposure as exposure,
    )

    r = ConflictRiskResult(country_iso2="UA", conflict_intensity_score=0.9)
    assert exposure(r, {"a": 2.0}, {"a": 1.0}) == 1.0, "overshoot not clamped"
    assert exposure(r, {"a": 1.0}, {"a": 1.5}) == 1.0, "exposure>1 not clamped"
    # well-formed inputs unchanged
    assert exposure(r, {"a": 0.6, "b": 0.4}, {"a": 1.0, "b": 0.0}) == pytest.approx(0.54, abs=1e-9)
    assert exposure(r, {"a": 0.5, "b": 0.5}, {"a": 1.0, "b": 1.0}) == pytest.approx(0.9, abs=1e-9)


# ---------------------------------------------------------------------------
# R186: an old event labelled a quiet country "civil_war"
# ---------------------------------------------------------------------------


def test_an_old_state_based_event_does_not_label_a_quiet_country():
    """violence_types is scoped to the 90-day window the classification keys on.

    Measured before the fix: one state-based event 300 days ago gave events_90d=0 and
    conflict_type="civil_war", while the intensity score from those same numbers was
    0.0 -- so the report printed "Civil War" beside an empty conflict.
    """
    from datetime import date, timedelta

    from operator1.features.conflict_risk import _analyze_ucdp_events

    old = (date.today() - timedelta(days=300)).isoformat()
    recent = (date.today() - timedelta(days=10)).isoformat()

    old_only = _analyze_ucdp_events([{"date_start": old, "best": 5, "type_of_violence": 1}])
    assert old_only["events_90d"] == 0
    assert old_only["conflict_type"] == "none", (
        f"an old event labelled the country {old_only['conflict_type']!r} with 0 recent events"
    )

    # and a recent state-based event still classifies
    still = _analyze_ucdp_events([{"date_start": recent, "best": 5, "type_of_violence": 1}])
    assert still["conflict_type"] == "civil_war"
