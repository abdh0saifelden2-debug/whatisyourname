"""The policy-risk score must not depend on the size of the keyword taxonomy.

The previous normalisation was:

    score = total_hits / (total_keywords * 0.05)

where `total_keywords` is the size of the whole `_POLICY_RISK_TAXONOMY` dict (60
when this was written, so 3 hits saturated the score). The consequence is
one-directional and invisible: editing **any** category -- adding one word to
"trade" -- moves the shared denominator and therefore **rescales every score**,
including scores for articles that mention none of the edited words. A relevance
score should not depend on how many words the dictionary happens to contain.

The fix pins the saturation point as a constant derived from the old effective
value (`60 x 0.05 = 3`), so **every current score is unchanged** -- this is a
pure refactor at default settings, verified below -- while the coupling is gone.
It is now tunable via `news_sentiment.policy_risk_saturate_at`, like the conflict
weights already are.
"""

from __future__ import annotations

import pandas as pd
import pytest

import operator1.features.news_sentiment as ns
from operator1.features.news_sentiment import (
    _POLICY_RISK_SATURATE_AT,
    _compute_policy_risk_score,
)


def _old_normalisation(text: str) -> float:
    """The previous expression, reproduced exactly for comparison."""
    taxonomy = ns._POLICY_RISK_TAXONOMY
    total_keywords = sum(len(v) for v in taxonomy.values())
    text_lower = text.lower()
    hits = sum(sum(1 for kw in kws if kw in text_lower) for kws in taxonomy.values())
    if hits == 0:
        return 0.0
    return min(1.0, hits / max(total_keywords * 0.05, 1))


# ---------------------------------------------------------------------------
# It is a pure refactor


@pytest.mark.parametrize(
    "text",
    [
        "",
        "tariff",
        "tariff and sanctions",
        "tariff war sanctions embargo",
        "inflation target and rate hike",
        "nothing relevant here at all",
        "regulation fine penalty compliance",
        "war invasion missile nuclear",
    ],
)
def test_scores_are_identical_to_the_previous_expression(text):
    """No published number moves. This is the whole justification for the refactor."""
    old = _old_normalisation(text)
    new, _ = _compute_policy_risk_score(text)
    assert abs(old - new) < 1e-12, f"{text!r}: {old} -> {new}"


def test_the_constant_reproduces_the_old_effective_value():
    """The constant must be the old saturation point, not a fresh guess."""
    taxonomy_size = sum(len(v) for v in ns._POLICY_RISK_TAXONOMY.values())
    assert pytest.approx(taxonomy_size * 0.05, abs=0.5) == _POLICY_RISK_SATURATE_AT


# ---------------------------------------------------------------------------
# The coupling is gone -- the point of the change


def test_editing_the_taxonomy_no_longer_rescales_scores(monkeypatch):
    """Adding keywords must not move the score of an unrelated article."""
    before, _ = _compute_policy_risk_score("tariff")

    # Simulate a taxonomy edit: ten new words in one category.
    edited = {k: list(v) for k, v in ns._POLICY_RISK_TAXONOMY.items()}
    edited["trade"].extend(f"newkw{i}" for i in range(10))
    monkeypatch.setattr(ns, "_POLICY_RISK_TAXONOMY", edited)

    after, _ = _compute_policy_risk_score("tariff")
    assert after == before, f"a taxonomy edit moved an unrelated score: {before} -> {after}"


def test_the_old_expression_would_have_moved(monkeypatch):
    """Negative control: prove the coupling existed, so the fix is not vacuous."""
    before = _old_normalisation("tariff")

    edited = {k: list(v) for k, v in ns._POLICY_RISK_TAXONOMY.items()}
    edited["trade"].extend(f"newkw{i}" for i in range(10))
    monkeypatch.setattr(ns, "_POLICY_RISK_TAXONOMY", edited)

    after = _old_normalisation("tariff")
    assert after != before, (
        "the old expression was expected to move when the taxonomy grew; "
        "if it does not, this fixture no longer demonstrates the problem"
    )


# ---------------------------------------------------------------------------
# The score is still sane


def test_known_articles_still_score_as_expected():
    assert _compute_policy_risk_score("")[0] == 0.0
    assert _compute_policy_risk_score("nothing about policy here")[0] == 0.0
    assert _compute_policy_risk_score("tariff")[0] > 0
    hits, category = _compute_policy_risk_score("tariff war sanctions embargo")
    assert hits == 1.0, "enough distinct hits should still saturate"
    assert category in ns._POLICY_RISK_TAXONOMY


def test_the_score_is_bounded():
    text = " ".join(kw for kws in ns._POLICY_RISK_TAXONOMY.values() for kw in kws)
    score, _ = _compute_policy_risk_score(text)
    assert 0.0 <= score <= 1.0


def test_the_dominant_category_is_reported():
    _, category = _compute_policy_risk_score("tariff and trade war and embargo")
    assert category == "trade"
    _, category2 = _compute_policy_risk_score("war invasion missile")
    assert category2 == "geopolitical"


def test_it_reaches_the_cache_columns():
    """The function feeds cached columns, so the refactor must not break wiring."""
    news = pd.DataFrame(
        {
            "title": ["tariff war and sanctions imposed"],
            "publishedDate": ["2023-01-05"],
        }
    )
    idx = pd.bdate_range("2023-01-02", periods=10)
    cache = pd.DataFrame({"close": range(10)}, index=idx)
    out, _ = ns.compute_news_sentiment(cache, news_df=news, symbol="T", market_id="us_sec_edgar")
    assert "policy_risk_score" in out.columns
    assert out["policy_risk_score"].notna().any()
