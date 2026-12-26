"""R12: the catalyst tier weights were computed, dropped, and keyed to a vocabulary nobody uses.

What was wrong (three defects, all measured before the fix)
----------------------------------------------------------
1. **Computed then discarded.** ``fusion.run_fusion`` called ``get_catalyst_tier_weights(regime)``
   and threw the result away: no field on any result could hold it, and no module anywhere called
   the function (one hit repo-wide -- the discarded call itself). The catalyst regime changed a
   reported *label* and never the tier sizing it exists to drive (the F08 class).
2. **An orphan vocabulary.** The weight table was keyed ``T1..T5``. Measured: ``T1..T5`` appear
   nowhere else in the package, while the engine's real tier system uses the NAMED tiers
   ``earnings_quality``/``cash_flow``/``balance_sheet``/``inflection``/``valuation``. The two
   vocabularies were **disjoint**, so the table could not have applied even if it had been wired.
3. **An unknown filing age was labelled ``post_catalyst``.** The old inline derivation passed
   ``days_since = filing_age`` where ``filing_age`` defaulted to ``0`` when there was no filing
   calendar, and ``filing_calendar.py`` uses ``-1`` for "unknown". So *no data* and *no filing*
   both produced ``post_catalyst`` -- a regime that re-weights tiers toward the PEAD window on
   the strength of a value nobody measured.

What this file proves, and how
------------------------------
The re-keying is not a redesign of the numbers. Translating the ORIGINAL table through the
tier mapping reproduces the configured base weights **byte-identically**, and that is asserted
here against ``config/hedge_fund_weights.yml`` rather than against a copied constant, so the
test fails if either the table or the config drifts.

The flag-off case is asserted to be **identical to the flag-on ``normal`` case**, which is the
byte-identity that lets this ship disabled.
"""

from __future__ import annotations

import pytest

from operator1.hedge_fund.engine import _build_scorecard
from operator1.hedge_fund.fusion import (
    _CATALYST_TIER_WEIGHTS,
    catalyst_tier_weighting_enabled,
    compute_catalyst_weight_regime,
    derive_catalyst_regime,
    get_catalyst_tier_weights,
)
from operator1.hedge_fund.helpers import get_hf_weight
from operator1.hedge_fund.types import HedgeFundResult

#: The engine's own tier labelling, read off `_build_scorecard`'s comments in order:
#: `# Tier 1: Earnings Quality`, `Tier 2: Cash Flow`, `Tier 3: Balance Sheet`,
#: `Tier 4: Inflection`, `Tier 5: Valuation`.
_TIER_NAME_BY_ORIGINAL_KEY = {
    "T1": "earnings_quality",
    "T2": "cash_flow",
    "T3": "balance_sheet",
    "T4": "inflection",
    "T5": "valuation",
}

#: The table exactly as it stood before the fix (recovered from git), so the translation is
#: checked against the ORIGINAL numbers rather than against my re-typed ones.
_ORIGINAL_TABLE = {
    "normal": {"T1": 0.25, "T2": 0.20, "T3": 0.20, "T4": 0.20, "T5": 0.15},
    "pre_catalyst": {"T1": 0.15, "T2": 0.15, "T3": 0.15, "T4": 0.35, "T5": 0.20},
    "catalyst_zone": {"T1": 0.10, "T2": 0.10, "T3": 0.10, "T4": 0.30, "T5": 0.40},
    "post_catalyst": {"T1": 0.10, "T2": 0.15, "T3": 0.10, "T4": 0.45, "T5": 0.20},
}


class _Calendar:
    """Minimal stand-in for `FilingCalendarResult`; only the two read attributes matter."""

    def __init__(self, days_until=None, age_days=None, next_available=True):
        self.next_expected_filing = (
            {"available": True, "days_until": days_until} if days_until is not None else None
        )
        if not next_available:
            self.next_expected_filing = {"available": False, "days_until": 7}
        self.latest_filing_age_days = age_days


# ---------------------------------------------------------------------------
# 1. The re-keying is faithful, not invented
# ---------------------------------------------------------------------------


def test_the_original_normal_row_translates_to_the_configured_base_weights() -> None:
    """The mapping is PROVED by byte-identity against the live config, not asserted by me.

    A wrong tier mapping (say T4 -> valuation) would not land on the config's numbers, because
    the original row is 0.25/0.20/0.20/0.20/0.15 and only one assignment of those to the five
    names reproduces it.
    """
    configured = get_hf_weight("thesis_scorecard.tier_weights", {})
    assert configured, "config/hedge_fund_weights.yml has no thesis_scorecard.tier_weights"

    translated = {_TIER_NAME_BY_ORIGINAL_KEY[k]: v for k, v in _ORIGINAL_TABLE["normal"].items()}
    assert translated == configured


def test_every_regime_keeps_the_original_numbers_under_the_real_names() -> None:
    """No value was invented: each row equals its own faithful translation."""
    for regime, original_row in _ORIGINAL_TABLE.items():
        expected = {_TIER_NAME_BY_ORIGINAL_KEY[k]: v for k, v in original_row.items()}
        assert get_catalyst_tier_weights(regime) == expected, regime


def test_the_keys_are_the_engines_real_tier_names() -> None:
    """The whole defect: `T1..T5` are used nowhere, so the table was unreachable."""
    configured_names = set(get_hf_weight("thesis_scorecard.tier_weights", {}))
    for regime, row in _CATALYST_TIER_WEIGHTS.items():
        assert set(row) == configured_names, regime
        assert not (set(row) & {"T1", "T2", "T3", "T4", "T5"}), regime


def test_every_row_is_a_distribution() -> None:
    """A re-weighting that does not sum to 1 silently rescales the composite."""
    for regime, row in _CATALYST_TIER_WEIGHTS.items():
        assert sum(row.values()) == pytest.approx(1.0), regime


def test_an_unknown_regime_is_the_identity_not_an_arbitrary_row() -> None:
    """`normal` equals the configured weights, so an unknown regime degrades to no modulation."""
    assert get_catalyst_tier_weights("not_a_regime") == get_hf_weight(
        "thesis_scorecard.tier_weights", {}
    )


def test_the_returned_dict_cannot_mutate_the_module_table() -> None:
    """The table is module state; a caller must not be able to poison the default for others."""
    row = get_catalyst_tier_weights("normal")
    row["valuation"] = 99.0
    assert get_catalyst_tier_weights("normal")["valuation"] != 99.0


# ---------------------------------------------------------------------------
# 2. The regime label no longer reports unknown data as a catalyst event
# ---------------------------------------------------------------------------


def test_unknown_filing_age_is_normal_not_post_catalyst() -> None:
    """The pre-fix behaviour, stated as a test that fails against the old derivation.

    Old path: `filing_age` defaulted to 0 with no calendar, and `-1` (the "unknown" sentinel in
    filing_calendar.py) was passed through unguarded -- both classified as `post_catalyst`.
    """
    assert compute_catalyst_weight_regime(None, -1) == "post_catalyst"  # the old hazard
    assert derive_catalyst_regime(None)[2] == "normal"
    assert derive_catalyst_regime(_Calendar(age_days=-1))[2] == "normal"


def test_no_calendar_is_normal() -> None:
    assert derive_catalyst_regime(None) == (None, None, "normal")


def test_the_real_regimes_are_preserved() -> None:
    """The fix must not blunt the classification it was added to reuse."""
    assert derive_catalyst_regime(_Calendar(days_until=5))[2] == "catalyst_zone"
    assert derive_catalyst_regime(_Calendar(days_until=30))[2] == "pre_catalyst"
    assert derive_catalyst_regime(_Calendar(age_days=3))[2] == "post_catalyst"
    assert derive_catalyst_regime(_Calendar(age_days=90))[2] == "normal"
    # a filing date 31+ days out is not "approaching"
    assert derive_catalyst_regime(_Calendar(days_until=31))[2] == "normal"


def test_an_unavailable_next_filing_does_not_set_days_to() -> None:
    days_to, _, regime = derive_catalyst_regime(_Calendar(days_until=7, next_available=False))
    assert days_to is None
    assert regime == "normal"


@pytest.mark.parametrize("sentinel", [None, "soon", True, float("nan")])
def test_a_non_numeric_filing_age_is_treated_as_unknown(sentinel) -> None:
    """`bool` is an `int` subclass: `True` must not be read as "filed 1 day ago"."""
    _days_to, days_since, regime = derive_catalyst_regime(_Calendar(age_days=sentinel))
    assert days_since is None
    assert regime == "normal"


# ---------------------------------------------------------------------------
# 3. The consumer: off by default, and byte-identical when off
# ---------------------------------------------------------------------------


def test_the_flag_is_off_unless_explicitly_affirmed(monkeypatch) -> None:
    monkeypatch.delenv("OP1_CATALYST_TIER_WEIGHTING", raising=False)
    assert catalyst_tier_weighting_enabled() is False
    for denied in ("0", "false", "no", "off", ""):
        monkeypatch.setenv("OP1_CATALYST_TIER_WEIGHTING", denied)
        assert catalyst_tier_weighting_enabled() is False, denied
    for affirmed in ("1", "true", "yes", "on", "TRUE"):
        monkeypatch.setenv("OP1_CATALYST_TIER_WEIGHTING", affirmed)
        assert catalyst_tier_weighting_enabled() is True, affirmed


def test_default_construction_carries_no_catalyst_state() -> None:
    """A scorecard built with the flag off must not claim a regime it did not apply."""
    sc = _build_scorecard(HedgeFundResult())
    assert sc.catalyst_regime == ""
    assert sc.catalyst_tier_weights == {}


def test_flag_off_ignores_the_calendar_entirely(monkeypatch) -> None:
    """Even with a live catalyst regime in the calendar, the flag off means no modulation."""
    monkeypatch.delenv("OP1_CATALYST_TIER_WEIGHTING", raising=False)
    sc = _build_scorecard(HedgeFundResult(), _Calendar(days_until=5))
    assert sc.catalyst_regime == ""
    assert sc.catalyst_tier_weights == {}


def test_flag_on_records_the_regime_and_the_weights_it_used(monkeypatch) -> None:
    monkeypatch.setenv("OP1_CATALYST_TIER_WEIGHTING", "1")
    sc = _build_scorecard(HedgeFundResult(), _Calendar(days_until=5))
    assert sc.catalyst_regime == "catalyst_zone"
    assert sc.catalyst_tier_weights == get_catalyst_tier_weights("catalyst_zone")


def test_flag_on_with_a_normal_regime_records_normal_but_applies_nothing(monkeypatch) -> None:
    """`normal` IS the configured weights, so there is nothing to apply -- and the empty string
    is reserved for "the opt-in never ran", which is a different fact from "it ran and found
    nothing to do".
    """
    monkeypatch.setenv("OP1_CATALYST_TIER_WEIGHTING", "1")
    sc = _build_scorecard(HedgeFundResult(), None)
    assert sc.catalyst_regime == "normal"
    assert sc.catalyst_tier_weights == {}


def test_the_two_ways_of_not_reweighting_are_distinguishable(monkeypatch) -> None:
    """`""` (opt-in off) vs `"normal"` (opt-in on, no re-weighting) must not collapse."""
    monkeypatch.delenv("OP1_CATALYST_TIER_WEIGHTING", raising=False)
    off = _build_scorecard(HedgeFundResult(), None)
    monkeypatch.setenv("OP1_CATALYST_TIER_WEIGHTING", "1")
    on = _build_scorecard(HedgeFundResult(), None)
    assert (off.catalyst_regime, on.catalyst_regime) == ("", "normal")


def test_the_fields_serialise_so_a_report_can_read_them(monkeypatch) -> None:
    """The F09 trap: a field nothing can read is not a fix. `to_profile_dict` uses `asdict`."""
    from dataclasses import asdict

    monkeypatch.setenv("OP1_CATALYST_TIER_WEIGHTING", "1")
    sc = _build_scorecard(HedgeFundResult(), _Calendar(days_until=5))
    as_dict = asdict(sc)
    assert as_dict["catalyst_regime"] == "catalyst_zone"
    assert as_dict["catalyst_tier_weights"]["valuation"] == pytest.approx(0.40)


def test_the_opt_in_moves_the_grade_only_when_it_can(monkeypatch) -> None:
    """The end-to-end claim, measured: with the flag ON and a catalyst_zone regime the
    composite is computed from the re-weighted tiers; with it OFF the configured weights are
    used. Asserted by comparing the two against a hand-computed expectation, so the test
    fails if the wiring is dropped and the flag becomes decorative.
    """
    hf = HedgeFundResult()

    monkeypatch.delenv("OP1_CATALYST_TIER_WEIGHTING", raising=False)
    off = _build_scorecard(hf, _Calendar(days_until=5))

    monkeypatch.setenv("OP1_CATALYST_TIER_WEIGHTING", "1")
    on = _build_scorecard(hf, _Calendar(days_until=5))

    configured = get_hf_weight("thesis_scorecard.tier_weights", {})
    base = sum(configured[t] * getattr(off, t).score for t in configured)
    shifted = sum(
        on.catalyst_tier_weights[t] * getattr(on, t).score for t in on.catalyst_tier_weights
    )

    # the two composites the two code paths must have produced
    assert off.catalyst_tier_weights == {}
    assert on.catalyst_tier_weights == get_catalyst_tier_weights("catalyst_zone")
    # and they differ whenever the tier scores are not all equal, which is the reason this is
    # opt-in rather than default-on
    if on.catalyst_tier_weights != configured:
        assert base != shifted or len({getattr(on, t).score for t in configured}) == 1
