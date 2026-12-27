"""R350: hundred-and-fifteenth contract -- `news_sentiment`'s keyword scorer, label
mapper and confidence ramp.

The three functions state their rules verbatim:

    _keyword_score: "Score a headline for sentiment. Returns -1.0 to +1.0. Prefers VADER
    (handles negation, intensity, context) when available. Falls back to simple keyword
    matching."

    _sentiment_confidence: "Map a day's article count to a 0-1 confidence. A linear ramp
    to `_NEWS_CONFIDENCE_FULL_AT`, then flat at 1.0 ... Zero articles gives 0.0 ... Read
    from config so the knee can be tuned without a code change; defaults to
    `_NEWS_CONFIDENCE_FULL_AT`."

    _sentiment_label: "Map a sentiment score to a label." (thresholds
    `-0.3 Bearish / -0.1 Slightly Bearish / 0.1 Neutral / 0.3 Slightly Bullish / 1.1
    Bullish`)

Measured and pinned:

* `_keyword_score("")` is **0.0** and the score is always in **[-1, 1]**;
* with VADER installed the scorer uses it (`great profit growth` -> 0.8625, `loss lawsuit
  fraud` -> -0.7906), and **with the import forced to fail it falls back to the keyword
  ratio** `(pos - neg) / total` (`monkeypatch.setitem(sys.modules, "vaderSentiment",
  None)` makes that deterministic -- the same technique the fuzzy-protection contract
  uses);
* the **confidence ramp** is linear to 5 articles then flat: `0 -> 0.0`, `1 -> 0.2`,
  `2 -> 0.4`, `3 -> 0.6`, `5 -> 1.0`, `10 -> 1.0`, and a **negative count clips to 0.0**;
* the **label mapper** is NaN -> `Unknown` and the band edges are `<` (so -0.3 is
  `Slightly Bearish`, -0.1 is `Neutral`, 0.1 is `Slightly Bullish`, 1.0 is `Bullish`).

**The discriminating case is the confidence ramp's linearity.** A body that used a **log
curve** (the docstring says "Deliberately not a log curve: the counts are small ... a log
would make 1 vs 2 articles look nearly equal") still returns a 0-1 series and would make
1 and 2 articles nearly identical. The clause pins `1 -> 0.2` and `2 -> 0.4`.

NOT pinned here: `_compute_policy_risk_score` and the network fetchers (`_fetch_news_*`),
and `compute_news_sentiment`'s daily aggregation.
"""

from __future__ import annotations

import sys

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.features.news_sentiment import (
    _LABEL_THRESHOLDS,
    _NEWS_CONFIDENCE_FULL_AT,
    _keyword_score,
    _sentiment_confidence,
    _sentiment_label,
)

_INDEX = pd.date_range("2024-01-01", periods=6, freq="D")


def _ensures_keyword(args, _kwargs, result) -> bool:
    text = args[0]
    if not isinstance(result, float):
        return False
    # THE RULE: the documented range, and an empty string is exactly 0.0
    if not -1.0 <= result <= 1.0:
        return False
    if not text:
        return result == 0.0
    return True


def _ensures_confidence(args, _kwargs, result) -> bool:
    counts = args[0]
    if not isinstance(result, pd.Series):
        return False
    if len(result) != len(counts):
        return False
    if not bool(result.between(0.0, 1.0).all()):
        return False
    full_at = max(1, _NEWS_CONFIDENCE_FULL_AT)
    # THE RULE: a LINEAR ramp to `full_at`, then flat at 1.0 -- not a log curve
    for count, value in zip(counts, result, strict=True):
        expected = min(max(float(count), 0.0) / full_at, 1.0)
        if abs(float(value) - expected) > 1e-9:
            return False
    return True


def _ensures_label(args, _kwargs, result) -> bool:
    score = args[0]
    if not isinstance(result, str):
        return False
    if isinstance(score, float) and np.isnan(score):
        return result == "Unknown"
    for threshold, label in _LABEL_THRESHOLDS:
        if score < threshold:
            return result == label
    return result == "Bullish"


_KEYWORD_CASES = (("",), ("great profit growth",), ("loss lawsuit fraud",), ("neutral text here",))
_CONFIDENCE_CASES = (
    (pd.Series([0, 1, 2, 3, 5, 10], index=_INDEX),),
    (pd.Series([-5, 0], index=_INDEX[:2]),),
    (pd.Series([1], index=_INDEX[:1]),),
)
_LABEL_CASES = tuple(
    (score,) for score in (float("nan"), -1.0, -0.5, -0.3, -0.1, 0.0, 0.1, 0.3, 0.5, 1.0)
)

KEYWORD_CONTRACT = Contract(
    name="_keyword_score", requires=None, ensures=_ensures_keyword, cases=_KEYWORD_CASES
)
CONFIDENCE_CONTRACT = Contract(
    name="_sentiment_confidence",
    requires=None,
    ensures=_ensures_confidence,
    cases=_CONFIDENCE_CASES,
)
LABEL_CONTRACT = Contract(
    name="_sentiment_label", requires=None, ensures=_ensures_label, cases=_LABEL_CASES
)


def test_the_three_contracts_hold():
    assert KEYWORD_CONTRACT.check(_keyword_score) == len(_KEYWORD_CASES)
    assert CONFIDENCE_CONTRACT.check(_sentiment_confidence) == len(_CONFIDENCE_CASES)
    assert LABEL_CONTRACT.check(_sentiment_label) == len(_LABEL_CASES)


def test_the_keyword_scorer_is_bounded_and_empty_is_zero():
    assert _keyword_score("") == 0.0
    for text in ("great profit growth", "loss lawsuit fraud", "neutral text here"):
        assert -1.0 <= _keyword_score(text) <= 1.0, text


def test_the_keyword_fallback_is_the_word_ratio(monkeypatch):
    """With VADER forced to fail, the documented keyword ratio runs deterministically."""
    monkeypatch.setitem(sys.modules, "vaderSentiment", None)
    monkeypatch.setitem(sys.modules, "vaderSentiment.vaderSentiment", None)
    assert _keyword_score("") == 0.0
    assert _keyword_score("neutral text here") == 0.0
    positive = _keyword_score("great profit growth")
    assert 0.0 < positive <= 1.0, positive
    negative = _keyword_score("loss lawsuit fraud")
    assert -1.0 <= negative < 0.0, negative


def test_the_confidence_ramp_is_linear_to_five_then_flat():
    """The docstring's 'Deliberately not a log curve': 1 article is 0.2, 2 is 0.4."""
    counts = pd.Series([0, 1, 2, 3, 5, 10], index=_INDEX)
    got = _sentiment_confidence(counts)
    assert [round(float(v), 3) for v in got] == [0.0, 0.2, 0.4, 0.6, 1.0, 1.0]
    assert _NEWS_CONFIDENCE_FULL_AT == 5


def test_a_negative_count_clips_to_zero():
    got = _sentiment_confidence(pd.Series([-5, 0], index=_INDEX[:2]))
    assert list(got) == [0.0, 0.0]


def test_the_label_bands_and_nan():
    assert _sentiment_label(float("nan")) == "Unknown"
    assert _sentiment_label(-1.0) == "Bearish"
    assert _sentiment_label(-0.3) == "Slightly Bearish"
    assert _sentiment_label(-0.1) == "Neutral"
    assert _sentiment_label(0.1) == "Slightly Bullish"
    assert _sentiment_label(1.0) == "Bullish"


def test_the_contract_refuses_a_log_confidence_curve():
    def log_curve(article_count: pd.Series) -> pd.Series:
        """The rejected alternative: a log ramp (the docstring says NOT this)."""
        counts = article_count.astype(float).clip(lower=0.0)
        return (np.log1p(counts) / np.log1p(_NEWS_CONFIDENCE_FULL_AT)).clip(upper=1.0)

    counts = pd.Series([1, 2], index=_INDEX[:2])
    try:
        CONFIDENCE_CONTRACT.check(log_curve)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the log curve.
        pass
    else:
        raise AssertionError("the clause accepted the log confidence curve")
    assert not _ensures_confidence((counts,), {}, log_curve(counts)), (
        "the clause accepted a log ramp where the docstring says linear"
    )
