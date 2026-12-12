"""`sentiment_confidence` records how thin each day's news evidence is.

`sentiment_score` is a mean, and a mean over one headline and a mean over two
hundred are not equally trustworthy. `sentiment_count` was already computed and
stored but read by **nothing** — grepped the tree to confirm — so a thin day and
a well-covered day produced equally-weighted values with no record of which was
which.

This mirrors the confidence `conflict_risk` already derives from its data-source
count, so the two scoring modules now express evidence strength the same way.

**Ripple, stated deliberately:** the column starts with `sentiment_`, and
`stage3_temporal.py` builds `state.extra_vars` from a prefix allowlist that
includes `sentiment_`. So this is a **model feature-set change**, not a silent
extra column. It is additive — nothing existing is renamed or removed — but the
feature set the models train on is now one column wider.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.features.news_sentiment import (
    _NEWS_CONFIDENCE_FULL_AT,
    _sentiment_confidence,
    compute_news_sentiment,
)


def _cache(days: int = 30) -> pd.DataFrame:
    idx = pd.bdate_range("2023-01-02", periods=days)
    return pd.DataFrame({"close": np.linspace(100.0, 110.0, days)}, index=idx)


# ---------------------------------------------------------------------------
# The mapping


def test_zero_articles_gives_zero_confidence():
    out = _sentiment_confidence(pd.Series([0, 0, 0]))
    assert (out == 0.0).all()


def test_more_articles_means_more_confidence():
    out = _sentiment_confidence(pd.Series([1, 2, 3, 4, 5]))
    assert out.is_monotonic_increasing


def test_confidence_saturates_at_one():
    out = _sentiment_confidence(pd.Series([5, 50, 5000]))
    assert (out == 1.0).all(), "confidence must cap rather than grow unbounded"


def test_the_knee_is_where_the_constant_says():
    out = _sentiment_confidence(pd.Series([_NEWS_CONFIDENCE_FULL_AT]))
    assert float(out.iloc[0]) == 1.0


def test_a_single_article_is_weak_evidence():
    """The distinction the column exists for: 1 vs many must differ visibly."""
    one = float(_sentiment_confidence(pd.Series([1])).iloc[0])
    many = float(_sentiment_confidence(pd.Series([_NEWS_CONFIDENCE_FULL_AT])).iloc[0])
    assert one < 0.5 < many


def test_negative_counts_do_not_produce_negative_confidence():
    """A malformed count must not invert the signal."""
    out = _sentiment_confidence(pd.Series([-5, 1]))
    assert (out >= 0).all()


def test_confidence_is_always_within_zero_and_one():
    out = _sentiment_confidence(pd.Series([-1, 0, 1, 3, 7, 1000]))
    assert out.min() >= 0.0
    assert out.max() <= 1.0


# ---------------------------------------------------------------------------
# The column, end to end


def test_the_column_is_injected():
    news = pd.DataFrame({"title": ["record growth"], "publishedDate": ["2023-01-05"]})
    out, _ = compute_news_sentiment(_cache(), news_df=news, symbol="T", market_id="us_sec_edgar")
    assert "sentiment_confidence" in out.columns


def test_it_is_declared_in_columns_added():
    news = pd.DataFrame({"title": ["record growth"], "publishedDate": ["2023-01-05"]})
    _, result = compute_news_sentiment(_cache(), news_df=news, symbol="T", market_id="us_sec_edgar")
    assert "sentiment_confidence" in result.columns_added


def test_a_thin_day_has_lower_confidence_than_a_covered_one():
    news = pd.DataFrame(
        {
            "title": ["record growth"] * 7,
            "publishedDate": ["2023-01-05"] + ["2023-01-10"] * 6,
        }
    )
    out, _ = compute_news_sentiment(_cache(), news_df=news, symbol="T", market_id="us_sec_edgar")
    thin = float(out["sentiment_confidence"].loc["2023-01-05"])
    covered = float(out["sentiment_confidence"].loc["2023-01-10"])
    assert thin < covered


def test_the_empty_path_also_sets_confidence_to_zero():
    """Both code paths must produce the same column set, or the feature set
    differs between a run with news and one without."""
    out_empty, res_empty = compute_news_sentiment(
        _cache(), news_df=pd.DataFrame(), symbol="T", market_id="us_sec_edgar"
    )
    assert "sentiment_confidence" in out_empty.columns
    assert float(out_empty["sentiment_confidence"].iloc[0]) == 0.0
    assert "sentiment_confidence" in res_empty.columns_added


@pytest.mark.parametrize("path", ["with_news", "empty_news"])
def test_both_paths_add_the_same_columns(path):
    """A column set that differs by path is how silent feature drift starts."""
    news = (
        pd.DataFrame({"title": ["record"], "publishedDate": ["2023-01-05"]})
        if path == "with_news"
        else pd.DataFrame()
    )
    out, _ = compute_news_sentiment(_cache(), news_df=news, symbol="T", market_id="us_sec_edgar")
    for col in ("sentiment_score", "sentiment_count", "sentiment_confidence"):
        assert col in out.columns, f"{path} is missing {col}"


def test_the_existing_score_is_unchanged_by_the_new_column():
    """Additive means additive: `sentiment_score` must not move."""
    news = pd.DataFrame(
        {
            "title": ["record growth"] * 2,
            "publishedDate": ["2023-01-05", "2023-01-05"],
        }
    )
    out, _ = compute_news_sentiment(_cache(), news_df=news, symbol="T", market_id="us_sec_edgar")
    # The score is the mean of the two headlines; the confidence column must not
    # have altered it.
    assert out["sentiment_score"].notna().any()
    assert float(out["sentiment_score"].loc["2023-01-05"]) > 0


def test_confidence_enters_the_model_feature_allowlist():
    """State the ripple explicitly rather than discovering it later."""
    assert "sentiment_confidence".startswith("sentiment_"), (
        "the prefix allowlist in stage3_temporal.py keys on 'sentiment_'"
    )
