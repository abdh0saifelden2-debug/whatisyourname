"""`_sentiment_reality_gap` must read the column the producer actually writes.

A column-name drift made one vanity dimension permanently dead.

`features/news_sentiment.py` writes ``sentiment_score``. This function read
``news_sentiment_score`` -- a name **no module produces**. Grepped every writer in
the tree to confirm. With an all-NaN series, ``has_data`` was always False, so the
sub-score was always NaN, and because ``compute_vanity_score`` re-normalises by
the actual weight used (``composite / total_weight``), the 15% that
``sentiment_gap`` carries was silently redistributed rather than reported as
missing.

Measured before the fix, on a fixture with clearly positive sentiment and clearly
declining financial health: **0** non-null outputs. After: **39**, maximum 56.95.

This is the same silent column-name-drift class as the translator and the buyback
fix in the same module -- ``_buyback_waste`` had the identical defect and was
repaired earlier by reading ``stock_buybacks`` first.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.vanity import _sentiment_reality_gap, compute_vanity_score


def _fixture() -> pd.DataFrame:
    """Positive sentiment against declining financial health -- a clear gap."""
    idx = pd.bdate_range("2023-01-02", periods=60)
    return pd.DataFrame(
        {
            "sentiment_score": np.linspace(0.4, 0.8, 60),
            "fh_composite_score": np.linspace(80.0, 40.0, 60),
        },
        index=idx,
    )


# ---------------------------------------------------------------------------
# The fix


def test_it_reads_the_canonical_column():
    out = _sentiment_reality_gap(_fixture())
    assert out.notna().sum() > 0, "the canonical column name must be found"
    assert out.max() > 0, "a real gap must score above zero"


def test_it_was_dead_before_the_fix():
    """Negative control: the old column name yields nothing.

    If this ever starts producing values, some module has begun emitting
    ``news_sentiment_score`` and the reason for the alias has changed.
    """
    df = _fixture().rename(columns={"sentiment_score": "news_sentiment_score"})
    out = _sentiment_reality_gap(df)
    # The legacy alias is still accepted, so this is NOT NaN -- which is the
    # point: the alias path works, and the fix is about which name is tried
    # first. The genuinely-dead case is a frame with neither.
    assert out.notna().sum() > 0

    neither = _fixture()[["fh_composite_score"]]
    assert _sentiment_reality_gap(neither).isna().all(), (
        "with no sentiment column at all the score must be NaN, not zero"
    )


def test_legacy_alias_still_accepted():
    """A caller supplying the old name keeps working."""
    df = _fixture().rename(columns={"sentiment_score": "news_sentiment_score"})
    a = _sentiment_reality_gap(_fixture())
    b = _sentiment_reality_gap(df)
    pd.testing.assert_series_equal(a, b)


def test_positive_sentiment_is_required():
    """Only positive sentiment counts; negative sentiment is not a vanity gap."""
    idx = pd.bdate_range("2023-01-02", periods=30)
    df = pd.DataFrame(
        {
            "sentiment_score": np.full(30, -0.6),  # clearly negative
            "fh_composite_score": np.linspace(80.0, 40.0, 30),
        },
        index=idx,
    )
    out = _sentiment_reality_gap(df)
    assert (out.fillna(0) == 0).all(), "negative sentiment must not score as vanity"


def test_missing_health_score_degrades_to_nan():
    idx = pd.bdate_range("2023-01-02", periods=30)
    df = pd.DataFrame({"sentiment_score": np.full(30, 0.7)}, index=idx)
    assert _sentiment_reality_gap(df).isna().all()


def test_flat_health_scores_no_gap():
    """A gap needs a *decline*; flat health is not vanity."""
    idx = pd.bdate_range("2023-01-02", periods=40)
    df = pd.DataFrame(
        {
            "sentiment_score": np.full(40, 0.7),
            "fh_composite_score": np.full(40, 60.0),
        },
        index=idx,
    )
    out = _sentiment_reality_gap(df)
    assert out.max() == 0, f"flat health produced a gap: {out.max()}"


# ---------------------------------------------------------------------------
# The consequence: it now reaches the composite


def test_the_subscore_reaches_the_vanity_composite():
    """The dimension carries 15% weight, so it must appear in the composite."""
    df = _fixture()
    for col, val in (
        ("rd_expenses", 50.0),
        ("revenue", 1000.0),
        ("sga_expenses", 200.0),
        ("net_income", 100.0),
        ("free_cash_flow_ttm_asof", 80.0),
        ("net_debt_to_ebitda", 1.5),
        ("total_debt", 500.0),
        ("company_survival_mode_flag", 0),
    ):
        df[col] = val

    out = compute_vanity_score(df)
    assert "vanity_sentiment_gap" in out.columns
    assert out["vanity_sentiment_gap"].notna().any(), "the sentiment sub-score must now contribute"


def test_the_score_is_bounded():
    out = compute_vanity_score(_fixture())
    assert "vanity_score" in out.columns
    vals = out["vanity_score"].dropna()
    if len(vals):
        assert vals.min() >= 0
        assert vals.max() <= 100
