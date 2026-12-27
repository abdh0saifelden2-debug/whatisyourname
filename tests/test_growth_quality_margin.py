"""Half of the growth-quality score came from literals, and a declared field was never set (R169).

`operator1/hedge_fund/engine.py::_compute_growth_quality` weights four components into
`score` (0-100, HIGHER IS BETTER -- `_score_label`: >=80 excellent):

    organic_fraction_weight  0.50   computed
    margin_adjusted_weight   0.25   <-- `* 50`
    incremental_roic_weight  0.15   <-- `* 50`
    concentration_weight     0.10   <-- `* 50`

`margin_adjusted_growth` was DECLARED on `GrowthQualityResult` and never assigned, even
though its input (`income_df`) is already a parameter. It is now computed as revenue
growth plus the net-margin change over the same window -- so a company growing 20% while
its margin falls 5pp no longer scores as if it grew cleanly.

`incremental_roic` and `concentration` keep the neutral 50 and say why: incremental ROIC
needs an invested-capital series this function is not given, and concentration needs
segment revenue, which exists in no input frame (R167 measured both).
"""

from __future__ import annotations

import pandas as pd
import pytest

from operator1.hedge_fund.engine import _compute_growth_quality

_IDX = pd.date_range("2024-01-01", periods=8, freq="QE")


def _frames(net_income: list[float], revenue: list[float]):
    """Frames whose length follows the shorter input, so a short-series case is a short frame."""
    n = min(len(net_income), len(revenue))
    index = _IDX[:n]
    income = pd.DataFrame({"revenue": revenue[:n], "net_income": net_income[:n]}, index=index)
    balance = pd.DataFrame({"goodwill": [10.0] * n}, index=index)
    return income, balance


def test_the_margin_adjusted_growth_is_now_recorded():
    """The field was declared and never assigned; it must carry a real value now."""
    up = _compute_growth_quality(*_frames([5, 6, 7, 8, 9, 10, 11, 12], [100] * 8))
    assert up.margin_adjusted_growth is not None
    # `iloc[-5]` is the 4th of 8 points, so the margin moves from 0.08 to 0.12 over the
    # window the code compares -- 0.04, not the 0.07 a first-observation reading implies.
    assert up.margin_adjusted_growth == pytest.approx(0.12 - 0.08)


def test_improving_margins_score_higher_than_falling_ones():
    """Direction: `score` is higher-is-better, so the term must RISE with margin."""
    up = _compute_growth_quality(*_frames([5, 6, 7, 8, 9, 10, 11, 12], [100] * 8))
    down = _compute_growth_quality(*_frames([12, 11, 10, 9, 8, 7, 6, 5], [100] * 8))

    assert up.score > down.score, (
        f"improving margins scored {up.score} vs falling {down.score} -- the "
        "margin-adjusted term is inverted"
    )


def test_the_term_is_no_longer_a_constant():
    up = _compute_growth_quality(*_frames([5, 6, 7, 8, 9, 10, 11, 12], [100] * 8))
    down = _compute_growth_quality(*_frames([12, 11, 10, 9, 8, 7, 6, 5], [100] * 8))
    assert up.score != down.score


def test_too_short_a_series_keeps_the_neutral_term():
    """Fewer than 5 quarters: no margin delta, so two different short series agree."""
    a = _compute_growth_quality(*_frames([5, 6, 7, 8], [100] * 4))
    b = _compute_growth_quality(*_frames([8, 7, 6, 5], [100] * 4))
    assert a.margin_adjusted_growth is None
    assert a.score == b.score


def test_the_two_uncomputable_terms_are_labelled_not_silent():
    """RECORDED: incremental ROIC and concentration have no input here."""
    import inspect

    import operator1.hedge_fund.engine as engine

    source = inspect.getsource(engine._compute_growth_quality)
    assert "no IC series here" in source or "invested-capital series" in source
    assert "no segment revenue" in source or "segment revenue" in source
    assert 'w.get("margin_adjusted_weight", 0.25) * margin_adj_score' in source, (
        "the margin-adjusted term is a literal again"
    )
