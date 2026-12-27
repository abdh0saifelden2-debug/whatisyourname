"""The renderer must SHOW the catalyst state, not merely compute it (R12's second half).

The first half of R12 fixed a value that was computed and dropped. A fix that produces a value
nothing can read would be the same defect in a new place (F09), so `ThesisScorecard` gained two
fields *and* the report section that displays them. This file holds that second half still: it
drives `_build_hf_scorecard` with a real profile dict and asserts what it prints.

Three states must be distinguishable in the output, because they are three different facts:

* ``""``         -- the opt-in never ran (the default), so the table shows no weights.
* ``"normal"``   -- the opt-in ran and found nothing to re-weight; no weights shown, and the
  line says so rather than leaving the reader to infer it.
* a real regime  -- the opt-in ran and re-weighted; the weights shown are the ones actually
  used, which is the whole point of printing them (the grade no longer follows the config).
"""

from __future__ import annotations

import pytest

from operator1.report.report_generator import _build_hf_scorecard


def _profile(scorecard: dict) -> dict:
    sc = {"available": True, "investment_grade": "B", "conviction": 6}
    for tier in ("earnings_quality", "cash_flow", "balance_sheet", "inflection", "valuation"):
        sc[tier] = {"score": 60, "label": "good"}
    sc.update(scorecard)
    return {"hedge_fund": {"available": True, "scorecard": sc}}


def test_the_default_state_prints_no_catalyst_line_and_no_weights() -> None:
    """Flag off: the section must look exactly as it did before this feature existed."""
    out = _build_hf_scorecard(_profile({}))
    assert "Catalyst regime" not in out
    assert "| Tier | Score | Label |" in out
    # no Weight column at all in the untouched case, so the output is byte-identical to before
    assert "Weight" not in out


def test_a_real_regime_prints_the_weights_that_were_used() -> None:
    """The load-bearing assertion: the printed weights are the APPLIED ones."""
    applied = {
        "earnings_quality": 0.10,
        "cash_flow": 0.10,
        "balance_sheet": 0.10,
        "inflection": 0.30,
        "valuation": 0.40,
    }
    out = _build_hf_scorecard(
        _profile({"catalyst_regime": "catalyst_zone", "catalyst_tier_weights": applied})
    )
    assert "catalyst_zone" in out
    assert "Valuation 40%" in out
    assert "Inflection 30%" in out
    # the per-tier column shows the applied weight, not the configured base weight
    assert "| Valuation | 60/100 | good | 40% |" in out
    assert "| Earnings Quality | 60/100 | good | 10% |" in out


def test_a_normal_regime_says_it_applied_nothing() -> None:
    """`normal` must not be silently absent: the reader should know the opt-in ran."""
    out = _build_hf_scorecard(_profile({"catalyst_regime": "normal", "catalyst_tier_weights": {}}))
    assert "normal" in out
    assert "no re-weighting applied" in out


def test_the_three_states_are_distinguishable() -> None:
    """A reader must be able to tell "not run" from "ran, nothing to do" from "re-weighted"."""
    never = _build_hf_scorecard(_profile({}))
    nothing = _build_hf_scorecard(_profile({"catalyst_regime": "normal"}))
    applied = _build_hf_scorecard(
        _profile({"catalyst_regime": "post_catalyst", "catalyst_tier_weights": {"cash_flow": 0.3}})
    )
    assert never == _build_hf_scorecard(_profile({}))  # stable
    assert len({never, nothing, applied}) == 3


def test_a_partial_weight_dict_still_renders_a_well_formed_table() -> None:
    """A tier absent from the applied dict must still get a cell, or the table breaks."""
    out = _build_hf_scorecard(
        _profile({"catalyst_regime": "post_catalyst", "catalyst_tier_weights": {"cash_flow": 0.3}})
    )
    rows = [ln for ln in out.splitlines() if ln.startswith("| ") and "/100" in ln]
    assert rows, "no tier rows rendered"
    for row in rows:
        assert row.count("|") == 5, row  # 4 cells need 5 pipes


@pytest.mark.parametrize(
    "scorecard",
    [
        {"catalyst_regime": "catalyst_zone", "catalyst_tier_weights": None},
        {"catalyst_regime": "", "catalyst_tier_weights": {}},
        {"catalyst_regime": None},
    ],
)
def test_degenerate_values_do_not_crash_the_renderer(scorecard) -> None:
    """Profiles round-trip through JSON; a `null` must not take the whole section down."""
    out = _build_hf_scorecard(_profile(scorecard))
    assert "Investment Grade" in out
