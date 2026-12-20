"""The dividend-burn risk score had a hardcoded placeholder for 10% of its composite (R165).

`operator1/hedge_fund/engine.py::_compute_dividend_burn` weights four components into
`risk_score` (0-100, HIGHER = WORSE -- `types._risk_label`: >=70 high_risk):

    div_fcf_weight        0.40
    debt_service_weight   0.30
    wc_drain_weight       0.20
    earnings_vol_weight   0.10   <-- was `vol_score = 50  # placeholder`

Measured consequence of the placeholder: whatever the earnings pattern, that term
contributed the same 5.0 points (0.10 * 50), so `risk_score` could never reflect
earnings instability. `_compute_dividend_burn` is live (`engine.py:1892`), so this was
10% of a published risk score computed from nothing.

Fixed by computing the term from the quarterly `net_income` series the function
already has: the coefficient of variation (std / |mean|), scaled to 0-100. The
DIRECTION is the part that had to be measured, not guessed: `risk_score` is
higher-is-worse, so the mapping must RISE with CV. Mirroring `fcf_quality.py`'s capex
term (where lower volatility is the good answer) inverted it -- the first measurement
gave a stable earner 37.5 against a wildly uneven one at 27.9.
"""

from __future__ import annotations

import pandas as pd
import pytest

from operator1.hedge_fund.engine import _compute_dividend_burn

_IDX = pd.date_range("2024-01-01", periods=8, freq="QE")


def _frames(net_income: list[float]):
    """Three quarterly statements with the columns `_compute_dividend_burn` reads.

    The series length follows `net_income`, so a short-series case is a short frame
    rather than a length mismatch.
    """
    n = len(net_income)
    index = _IDX[:n]
    income = pd.DataFrame(
        {
            "net_income": net_income,
            "interest_expense": [1.0] * n,
            "ebit": [5.0] * n,
            "revenue": [20.0] * n,
            "ebt": [4.0] * n,
            "taxes": [1.0] * n,
        },
        index=index,
    )
    cashflow = pd.DataFrame(
        {"dividends_paid": [-1.0] * n, "operating_cash_flow": [5.0] * n, "capex": [-1.0] * n},
        index=index,
    )
    balance = pd.DataFrame(
        {
            "current_assets": [10.0] * n,
            "current_liabilities": [8.0] * n,
            "total_assets": [50.0] * n,
            "total_equity": [25.0] * n,
        },
        index=index,
    )
    return income, cashflow, balance


_STABLE = [10.0] * 8
_WILD = [1.0, 20.0, 2.0, 18.0, 3.0, 30.0, 1.0, 25.0]


def test_the_volatility_term_moves_with_the_net_income_series():
    """The term is computed from `net_income`, not a constant.

    The first version of this fix recorded a `earnings_volatility` field on the result;
    the dead-dataclass-fields guard showed it was WRITE-ONLY in production (only the
    tests read it), so the field was removed and the term is observable through the
    score instead -- which is what the caller actually consumes.
    """
    stable = _compute_dividend_burn(*_frames(_STABLE))
    wild = _compute_dividend_burn(*_frames(_WILD))

    assert not hasattr(stable, "earnings_volatility"), (
        "a write-only field was re-added; the dead-field guard will flag it"
    )
    assert stable.risk_score != wild.risk_score
    # The difference IS the 0.10 weight times the score gap, within rounding.
    series = pd.Series(_WILD)
    cv = float(series.std() / series.abs().mean())
    expected_gap = 0.10 * min(1.0, cv) * 100.0
    assert abs(wild.risk_score - stable.risk_score) == pytest.approx(expected_gap, rel=0.05)


def test_higher_earnings_volatility_means_higher_risk():
    """The direction that was measured wrong on the first attempt.

    `risk_score` is higher-is-worse, so a wild earnings series must score ABOVE a
    constant one. Mirroring fcf_quality's capex mapping gave the opposite.
    """
    stable = _compute_dividend_burn(*_frames(_STABLE))
    wild = _compute_dividend_burn(*_frames(_WILD))

    assert wild.risk_score > stable.risk_score, (
        f"wild earnings scored {wild.risk_score} vs stable {stable.risk_score} -- "
        "the earnings-volatility term is inverted"
    )


def test_the_term_is_no_longer_a_constant_fifty():
    """The placeholder's fingerprint: two different earnings patterns, one risk score."""
    stable = _compute_dividend_burn(*_frames(_STABLE))
    wild = _compute_dividend_burn(*_frames(_WILD))

    assert stable.risk_score != wild.risk_score, (
        "the composite is still insensitive to earnings volatility -- "
        "is `vol_score` a hardcoded constant again?"
    )
    # And the spread is the weight times the score difference, not noise.
    weights = {"earnings_vol_weight": 0.10}
    assert weights["earnings_vol_weight"] * 100.0 >= abs(wild.risk_score - stable.risk_score)


def test_a_short_series_keeps_the_neutral_term():
    """Fewer than 4 quarters: no CV, so two different short series score the same.

    Comparing a 2-quarter frame against an 8-quarter one would not test this -- the
    other components differ with the history length. Two short frames that differ ONLY
    in net income must produce the same score, because the volatility term is neutral
    at that length.
    """
    a = _compute_dividend_burn(*_frames([10.0, 10.0]))
    b = _compute_dividend_burn(*_frames([1.0, 40.0]))

    assert a.risk_score == pytest.approx(b.risk_score), (
        "a 2-quarter series should fall back to the neutral term, so net income cannot move it"
    )


def test_the_placeholder_comment_is_gone():
    """The word 'placeholder' was the evidence; it must not come back beside a constant."""
    import inspect

    import operator1.hedge_fund.engine as engine

    source = inspect.getsource(engine._compute_dividend_burn)
    assert "vol_score = 50  # placeholder" not in source, "the hardcoded placeholder is back"
    assert "vol_score = min(1.0, cv) * 100.0" in source


def test_an_oscillating_earnings_series_scores_worse_than_a_flat_one():
    """The bug the code-review pass found in this very fix.

    The first version took the coefficient of variation of `abs(net_income)`. A series
    that alternates +10 / -10 is the MOST volatile shape there is, and `std(abs(x))` is
    0 for it -- so it measured exactly like a constant 10 (both CV 0, both risk 27.5).
    The spread must be taken on the SIGNED series, with `mean(abs(x))` only as the
    denominator (a signed mean cancels to zero on that same series).
    """
    osc = _compute_dividend_burn(*_frames([10.0, -10.0, 10.0, -10.0, 10.0, -10.0, 10.0, -10.0]))
    stable = _compute_dividend_burn(*_frames(_STABLE))

    assert osc.risk_score > stable.risk_score, (
        f"sign-flipping earnings scored {osc.risk_score} vs flat {stable.risk_score} -- "
        "the CV is being taken on abs() again and is blind to the sign flip"
    )
