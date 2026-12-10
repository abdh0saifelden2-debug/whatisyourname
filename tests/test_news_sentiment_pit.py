"""News sentiment must never propagate articles from outside the cache window.

The defect: when the articles lie outside the cache, `ffill` produced all-NaN and
the code fell back to `bfill`. That fills every *earlier* day with a *later*
article's score — placing a value on a day derived from news that had not been
published yet.

Measured before the fix, through the real entry point: a Jan–Feb 2023 cache and
one article dated 2026-12-10 gave `sentiment_score` = 0.3818 on **all 40 days**,
with `is_missing_sentiment` = 0, i.e. the cache claimed it had sentiment data
when the only evidence came from three years later.

Why this matters beyond backtests: GNews returns articles from "now", so any run
whose cache window ends before the fetch date received a fabricated constant
series. The comment in the original code justified the `bfill` as a fallback for
exactly that case, which is how a look-ahead came to be written down as a fix.

`reference_date` was added so an undated article can be anchored to the date being
analysed instead of to the wall clock. It is keyword-only with a `None` default,
so all existing callers keep working; the two production call sites
(`main.py`, `backtest_runner.py`) now pass it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.features.news_sentiment import compute_news_sentiment


def _cache(days: int = 40) -> pd.DataFrame:
    idx = pd.bdate_range("2023-01-02", periods=days)
    return pd.DataFrame({"close": np.linspace(100.0, 110.0, days)}, index=idx)


def _run(news: pd.DataFrame, reference_date=None):
    return compute_news_sentiment(
        _cache(),
        news_df=news,
        symbol="TEST",
        market_id="us_sec_edgar",
        reference_date=reference_date,
    )


# ---------------------------------------------------------------------------
# The defect


def test_future_articles_are_not_smeared_backwards():
    """The reproduction. Before the fix this filled all 40 days with one value."""
    news = pd.DataFrame(
        {"title": ["Company reports record growth"] * 3, "publishedDate": ["2026-12-10"] * 3}
    )
    out, _ = _run(news)

    assert out["sentiment_score"].isna().all(), (
        "articles dated 2026 must not produce a 2023 sentiment value"
    )
    assert (out["is_missing_sentiment"] == 1).all(), (
        "a window with no overlapping news must report the data as missing"
    )


def test_future_articles_produce_no_single_constant_value():
    """The specific shape of the bug: one value repeated across every day."""
    news = pd.DataFrame({"title": ["record growth"] * 3, "publishedDate": ["2026-12-10"] * 3})
    out, _ = _run(news)
    assert out["sentiment_score"].nunique(dropna=True) == 0


# ---------------------------------------------------------------------------
# reference_date


def test_reference_date_anchors_undated_articles_inside_the_window():
    """No publication date: the score lands on the analysed date, not today."""
    news = pd.DataFrame({"title": ["record growth"] * 3})  # no publishedDate column
    out, _ = _run(news, reference_date=pd.Timestamp("2023-01-20").date())

    scored = out["sentiment_score"].dropna()
    assert len(scored) > 0, "the anchor should place the score inside the window"
    assert pd.Timestamp("2023-01-20") in out.index


def test_undated_articles_without_a_reference_are_dropped_not_stamped():
    """The old fallback stamped today() on everything, manufacturing a series."""
    news = pd.DataFrame({"title": ["record growth"] * 3})  # no date, no reference
    out, _ = _run(news, reference_date=None)
    assert out["sentiment_score"].isna().all()


def test_reference_date_is_optional():
    """Backward compatibility: every existing caller omits it."""
    news = pd.DataFrame({"title": ["record growth"], "publishedDate": ["2023-01-05"]})
    out, _ = _run(news)  # no reference_date
    assert out["sentiment_score"].notna().any()


# ---------------------------------------------------------------------------
# The behaviour that must NOT change


def test_articles_inside_the_window_still_score():
    news = pd.DataFrame(
        {
            "title": ["record growth"] * 2 + ["bankruptcy warning"] * 2,
            "publishedDate": ["2023-01-05", "2023-01-05", "2023-01-20", "2023-01-20"],
        }
    )
    out, _ = _run(news)
    s = out["sentiment_score"]
    assert s.notna().any(), "in-window news must still produce a score"
    assert s.loc["2023-01-05"] > 0, "positive news must score positive"
    assert s.loc["2023-01-20"] < 0, "negative news must score negative"


def test_policy_risk_columns_also_have_no_look_ahead():
    """The same defect existed in the policy-risk path and is guarded too.

    `policy_risk_score` and `policy_risk_max` both had their own `bfill`
    fallback. A first pass fixed only `sentiment_score`; the module-wide
    source-level check below is what caught the other two.
    """
    news = pd.DataFrame(
        {
            "title": ["tariff war and sanctions imposed"] * 2,
            "publishedDate": ["2026-12-10"] * 2,
        }
    )
    out, _ = _run(news)
    if "policy_risk_score" in out.columns:
        assert out["policy_risk_score"].isna().all(), (
            "future articles must not produce a 2023 policy-risk reading"
        )
    if "policy_risk_max" in out.columns:
        assert out["policy_risk_max"].isna().all()


def test_no_bfill_anywhere_in_the_module():
    """Guard the class of defect, not just the one path.

    A `bfill` on a news series is a look-ahead by definition: it moves a later
    observation onto an earlier day. This check is deliberately module-wide
    because the first pass fixed one of three occurrences.

    Comments and docstrings are stripped first, so the explanatory mentions of
    the word `bfill` do not trip the check -- only real calls matter.
    """
    import inspect
    import re

    import operator1.features.news_sentiment as mod

    src = inspect.getsource(mod)
    # Remove docstrings, then drop comment-only lines.
    code = re.sub(r'""".*?"""', "", src, flags=re.S)
    code = "\n".join(line for line in code.splitlines() if not line.strip().startswith("#"))

    assert 'method="bfill"' not in code, "a bfill call reappeared in news_sentiment"
    assert ".bfill()" not in code, "a bfill call reappeared in news_sentiment"


def test_missing_flag_distinguishes_absent_from_neutral():
    """`is_missing_sentiment` exists so "no news" is not read as "neutral news"."""
    news = pd.DataFrame({"title": ["x"], "publishedDate": ["2026-01-01"]})
    out, _ = _run(news)
    assert (out["is_missing_sentiment"] == 1).all()

    neutral = pd.DataFrame(
        {"title": ["the company issued a statement"] * 2, "publishedDate": ["2023-01-05"] * 2}
    )
    out2, _ = _run(neutral)
    assert (out2["is_missing_sentiment"] == 0).any(), (
        "in-window articles must clear the missing flag even if the tone is neutral"
    )


@pytest.mark.parametrize("days", [1, 2, 5])
def test_tiny_caches_do_not_crash(days):
    news = pd.DataFrame({"title": ["record"], "publishedDate": ["2023-01-05"]})
    idx = pd.bdate_range("2023-01-02", periods=days)
    cache = pd.DataFrame({"close": np.ones(days)}, index=idx)
    out, _ = compute_news_sentiment(cache, news_df=news, symbol="T", market_id="us_sec_edgar")
    assert "sentiment_score" in out.columns
