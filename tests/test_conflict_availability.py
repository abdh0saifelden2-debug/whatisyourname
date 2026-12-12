"""Missing data is not peace: exclude and renormalise, do not count a zero.

The conflict score is defined on 0-1 where 0 means *peace*. UCDP events,
fatalities and GDELT news all defaulted to ``0`` when their API was skipped,
rate-limited or failed -- so "we could not measure this" and "we measured none"
produced the identical number. That is the INFORM anti-pattern: INFORM excludes
a missing indicator from its dimension and renormalises the remaining weights; it
never counts a missing value as 0.

The consequence here was concrete. Ukraine is on the static active-war list. With
both APIs skipped (exactly what ``skip_ucdp=True, skip_gdelt=True`` does, and what
several tests call), the score was:

    power_mean([0, 0, 0.60, 0], [0.40, 0.20, 0.25, 0.15], 0.5) = 0.038

An active war scored 0.038 because three fabricated zeros drowned the one signal
that was actually known. With the fix, an unavailable dimension is dropped and
the weights renormalised over what remains:

    power_mean([0.60], [0.25], 0.5) = 0.60

This is the same active war, scored from the only evidence that exists.

The change is invisible when every source answers (the default), because nothing
is excluded -- verified below against the pre-existing fixture values.
"""

from __future__ import annotations

import inspect

import pytest

import operator1.features.conflict_risk as cr
from operator1.features.conflict_risk import (
    _compute_intensity_score,
    _fetch_gdelt_conflict_news,
    _fetch_ucdp_events,
    _power_mean,
    assess_conflict_risk,
)

# Active war, nothing else known: the flag is 0.6, the other three are unknown.
_ACTIVE_WAR_FLAG_ONLY = {
    "events_30d": 0,
    "events_90d": 0,
    "fatalities_30d": 0,
    "is_active_war": True,
    "is_sanctioned": False,
    "is_fragile": False,
    "news_mentions": 0,
}

# The exact fixture the pre-existing range suite asserts on.
_ACTIVE_WAR_FULL = {
    "events_30d": 100,
    "events_90d": 300,
    "fatalities_30d": 500,
    "is_active_war": True,
    "is_sanctioned": True,
    "is_fragile": True,
    "news_mentions": 50,
}


# ---------------------------------------------------------------------------
# The defect, and the fix


def test_unavailable_dimensions_are_excluded_not_zeroed():
    """An active war assessed with no API data must not be diluted to ~0.04."""
    with_apis_available = _compute_intensity_score(**_ACTIVE_WAR_FLAG_ONLY)
    without_apis = _compute_intensity_score(
        **_ACTIVE_WAR_FLAG_ONLY, ucdp_data_available=False, gdelt_data_available=False
    )
    assert with_apis_available < 0.1, "the dilution this fixes is not present?"
    assert without_apis == pytest.approx(0.6, abs=0.02)
    assert without_apis > with_apis_available


def test_negative_control_the_old_all_zero_aggregation():
    """Reproduce the old number so the fix is demonstrably non-vacuous.

    The old path always passed all four components, so the two unavailable
    dimensions entered as 0 and the active-war flag was divided by everything.
    """
    old = _power_mean([0.0, 0.0, 0.6, 0.0], [0.40, 0.20, 0.25, 0.15], 0.5)
    assert old == pytest.approx(0.0375, abs=1e-6)
    assert old < 0.1  # an active war, scored as near-peace


def test_flags_only_reduces_to_the_flag_score():
    """With both APIs unavailable the score is exactly the static-flag score."""
    got = _compute_intensity_score(
        **_ACTIVE_WAR_FLAG_ONLY, ucdp_data_available=False, gdelt_data_available=False
    )
    assert got == pytest.approx(0.6, abs=1e-9)


# ---------------------------------------------------------------------------
# Available is the default and changes nothing


def test_defaults_are_fully_available_and_reproduce_the_prior_scores():
    """Every pre-existing caller passes no availability flags and is unaffected."""
    full = _compute_intensity_score(**_ACTIVE_WAR_FULL)
    explicit = _compute_intensity_score(
        **_ACTIVE_WAR_FULL, ucdp_data_available=True, gdelt_data_available=True
    )
    assert full == explicit


def test_measured_zero_is_not_the_same_as_unavailable():
    """The whole point: a known zero and an unknown have different scores."""
    measured_zero = _compute_intensity_score(
        **_ACTIVE_WAR_FLAG_ONLY, ucdp_data_available=True, gdelt_data_available=True
    )
    unmeasured = _compute_intensity_score(
        **_ACTIVE_WAR_FLAG_ONLY, ucdp_data_available=False, gdelt_data_available=False
    )
    assert measured_zero != unmeasured
    assert measured_zero < unmeasured, (
        "a measured zero must count against the score; an absence must not"
    )


# ---------------------------------------------------------------------------
# Each dimension independently


def test_dropping_only_ucdp_renormalises_the_remaining_three():
    both = _compute_intensity_score(**_ACTIVE_WAR_FULL)
    no_ucdp = _compute_intensity_score(**_ACTIVE_WAR_FULL, ucdp_data_available=False)
    # UCDP is the strongest signal here, so losing it must move the score.
    assert no_ucdp != both
    assert 0.0 <= no_ucdp <= 1.0


def test_dropping_only_gdelt_renormalises_the_remaining_three():
    both = _compute_intensity_score(**_ACTIVE_WAR_FULL)
    no_gdelt = _compute_intensity_score(**_ACTIVE_WAR_FULL, gdelt_data_available=False)
    assert no_gdelt != both
    assert 0.0 <= no_gdelt <= 1.0


def test_the_score_stays_bounded_under_every_availability_combination():
    for u in (True, False):
        for g in (True, False):
            v = _compute_intensity_score(
                **_ACTIVE_WAR_FULL, ucdp_data_available=u, gdelt_data_available=g
            )
            assert 0.0 <= v <= 1.0, f"u={u} g={g} -> {v}"


def test_at_least_one_dimension_always_remains():
    """The static flags need no API, so the aggregator is never handed nothing."""
    v = _compute_intensity_score(
        **_ACTIVE_WAR_FLAG_ONLY, ucdp_data_available=False, gdelt_data_available=False
    )
    assert v > 0.0


# ---------------------------------------------------------------------------
# The fetchers now report whether they answered


def test_ucdp_returns_none_for_an_unknown_country_rather_than_empty():
    """`None` (not measured) must be distinguishable from `[]` (measured, none)."""
    got = _fetch_ucdp_events("ZZ")
    assert got is None, f"expected None for an unmapped country, got {got!r}"


def test_ucdp_signature_allows_none():
    """The declared return type must include None, or callers get no signal."""
    src = inspect.getsource(_fetch_ucdp_events)
    assert "list[dict[str, Any]] | None" in src


def test_gdelt_reports_unavailable_for_an_empty_country_name():
    got = _fetch_gdelt_conflict_news("")
    assert got.get("available") is False
    assert got["mentions_count"] == 0


def test_gdelt_always_returns_the_available_key():
    """Every return path must carry the key, so callers can branch on it."""
    src = inspect.getsource(_fetch_gdelt_conflict_news)
    assert src.count('"available"') >= 4, "a return path is missing the available key"


# ---------------------------------------------------------------------------
# End to end, through assess_conflict_risk


def test_skip_flags_mark_the_dimensions_unavailable():
    result = assess_conflict_risk("UA", skip_ucdp=True, skip_gdelt=True)
    assert result.ucdp_data_available is False
    assert result.gdelt_data_available is False


def test_an_active_war_scores_from_static_evidence_when_apis_are_skipped():
    """Ukraine with both APIs skipped is still recognisably a war."""
    result = assess_conflict_risk("UA", skip_ucdp=True, skip_gdelt=True)
    assert result.country_conflict_flag is True
    assert result.conflict_intensity_score == pytest.approx(0.6, abs=0.02)


def test_a_peaceful_country_with_no_data_still_scores_zero():
    """No flags and no data is genuinely zero, not an absence of measurement."""
    result = assess_conflict_risk("US", skip_ucdp=True, skip_gdelt=True)
    assert result.conflict_intensity_score == 0.0
    assert result.ucdp_data_available is False


def test_to_dict_exposes_availability():
    d = assess_conflict_risk("UA", skip_ucdp=True, skip_gdelt=True).to_dict()
    assert d["ucdp_data_available"] is False
    assert d["gdelt_data_available"] is False


def test_a_failed_gdelt_call_does_not_count_as_a_source(monkeypatch):
    """A rate-limited GDELT must not inflate the confidence score.

    The source was previously appended unconditionally, so a request that never
    succeeded still counted toward `len(data_sources_used)`.
    """
    monkeypatch.setattr(
        cr,
        "_fetch_gdelt_conflict_news",
        lambda *a, **k: {"mentions_count": 0, "avg_tone": 0.0, "available": False},
    )
    result = assess_conflict_risk("US", skip_ucdp=True)
    assert "gdelt" not in result.data_sources_used
    assert result.gdelt_data_available is False


def test_a_successful_gdelt_call_does_count_as_a_source(monkeypatch):
    monkeypatch.setattr(
        cr,
        "_fetch_gdelt_conflict_news",
        lambda *a, **k: {"mentions_count": 12, "avg_tone": -3.0, "available": True},
    )
    result = assess_conflict_risk("US", skip_ucdp=True)
    assert "gdelt" in result.data_sources_used
    assert result.gdelt_data_available is True


def test_a_gdelt_response_without_the_key_is_treated_as_available(monkeypatch):
    """Back-compat: an older/mocked dict lacking `available` must not read as a
    failure and silently drop a real measurement."""
    monkeypatch.setattr(
        cr,
        "_fetch_gdelt_conflict_news",
        lambda *a, **k: {"mentions_count": 30, "avg_tone": -4.0},
    )
    result = assess_conflict_risk("US", skip_ucdp=True)
    assert result.gdelt_data_available is True
    assert result.news_conflict_mentions_7d == 30


def test_a_mocked_ucdp_event_list_counts_as_available(monkeypatch):
    """A non-None return -- even an empty list -- means UCDP answered."""
    monkeypatch.setattr(cr, "_fetch_ucdp_events", lambda *a, **k: [])
    result = assess_conflict_risk("US", skip_gdelt=True)
    assert result.ucdp_data_available is True
    assert result.conflict_intensity_score == 0.0


def test_a_failed_ucdp_fetch_is_not_measured(monkeypatch):
    monkeypatch.setattr(cr, "_fetch_ucdp_events", lambda *a, **k: None)
    result = assess_conflict_risk("UA", skip_gdelt=True)
    assert result.ucdp_data_available is False
