"""R343: hundred-and-eighth contract -- `vanity._competitive_decay` and
`_sentiment_reality_gap`, the last two v2 components.

The two docstrings state their score logic verbatim:

    _competitive_decay: Use competitive_pressure_index (from game_theory.py) if
    available. Combine with peer_composite_rank decline. Higher score = losing
    competitive ground while maintaining facade.

    _sentiment_reality_gap: If ``sentiment_score`` > 0.3 (positive) AND
    ``fh_composite_score`` is declining, the gap signals vanity. Larger gap = higher score.
    ... The canonical cache column is ``sentiment_score`` -- that is the name
    ``features/news_sentiment.py`` writes. This function previously read
    ``news_sentiment_score``, which no module produces ... ``news_sentiment_score`` is
    still accepted as a legacy alias.

Measured and pinned:

* `_competitive_decay` is the **sum of three signals**: pressure x 50 (0.5 -> **25.0**,
  1.0 -> **50.0**), a peer-rank decline x 2 (a 10 -> 5 drop over 21 days -> **10.0**),
  and a margin squeeze x 100 (0.3 -> 0.1 -> **20.0**); it is **NaN with no data** and
  bounded in [0, 100];
* `_sentiment_reality_gap` is `sentiment.clip(0) * (-fh_delta).clip(0) * 5`: a 0.5
  sentiment with a 20-point health drop scores **50.0**; the **legacy alias
  `news_sentiment_score` gives the same 50.0**; **negative sentiment scores 0** (it is
  clipped to 0); **rising health scores 0**; and **no sentiment column is NaN**.

**The discriminating case is the sentiment column name.** The docstring records the
measured R112-era defect: reading `news_sentiment_score` (which nothing produces) made
the whole dimension **dead code** (0 non-null outputs where the correct name gives 39).
A body that reads only the legacy name still returns a 0-100 series and would be
all-NaN for the canonical cache. The clause pins that `sentiment_score` is read.

NOT pinned here: the composite weights and `_exec_comp_excess` / `_buyback_waste` /
`_marketing_excess` (the legacy three, each reading its own optional columns).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.vanity import _competitive_decay, _sentiment_reality_gap
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=60, freq="D")


def _frame(**columns: list[float]) -> pd.DataFrame:
    return pd.DataFrame(columns, index=_INDEX)


def _ensures_decay(args, _kwargs, result) -> bool:
    df = args[0]
    if not isinstance(result, pd.Series):
        return False
    if len(result) != len(df) or not result.index.equals(df.index):
        return False
    finite = result.dropna()
    if not bool(finite.between(0.0, 100.0).all()):
        return False
    pressure = df.get("competitive_pressure_index")
    peer_rank = df.get("peer_composite_rank")
    op_margin = df.get("operating_margin")
    if pressure is None and peer_rank is None and op_margin is None:
        return bool(result.isna().all())
    # THE RULE: the three contributions sum, each with its documented scale
    score = pd.Series(0.0, index=df.index)
    if pressure is not None and pressure.notna().any():
        score = score + (pressure * 50.0).fillna(0)
    if peer_rank is not None and peer_rank.notna().any():
        delta = peer_rank - peer_rank.shift(21)
        score = score + ((-delta).clip(lower=0) * 2.0).fillna(0)
    if op_margin is not None and op_margin.notna().any():
        delta = op_margin - op_margin.shift(21)
        score = score + ((-delta).clip(lower=0) * 100.0).fillna(0)
    expected = score.clip(0.0, 100.0)
    return bool((result.dropna() - expected[result.notna()]).abs().max() < 1e-9)


def _ensures_gap(args, _kwargs, result) -> bool:
    df = args[0]
    if not isinstance(result, pd.Series):
        return False
    if len(result) != len(df) or not result.index.equals(df.index):
        return False
    finite = result.dropna()
    if not bool(finite.between(0.0, 100.0).all()):
        return False
    # THE RULE: the CANONICAL column is `sentiment_score`; the legacy name is an alias
    sentiment = df.get("sentiment_score")
    if sentiment is None:
        sentiment = df.get("news_sentiment_score", pd.Series(np.nan, index=df.index))
    fh_composite = df.get("fh_composite_score")
    if sentiment is None or fh_composite is None:
        return bool(result.isna().all())
    has_data = sentiment.notna() & fh_composite.notna()
    if bool((result[~has_data].notna()).any()):
        return False
    delta = fh_composite - fh_composite.shift(21)
    expected = (sentiment.clip(lower=0) * (-delta).clip(lower=0) * 5.0).clip(0.0, 100.0)
    both = has_data & expected.notna()
    if not bool(both.any()):
        return True
    return bool((result[both] - expected[both]).abs().max() < 1e-9)


_DECAY_CASES = (
    (_frame(competitive_pressure_index=[0.5] * 60),),
    (_frame(competitive_pressure_index=[1.0] * 60),),
    (_frame(peer_composite_rank=[10.0] * 39 + [5.0] * 21),),
    (_frame(operating_margin=[0.3] * 39 + [0.1] * 21),),
    (_frame(x=[1.0] * 60),),
)
_GAP_CASES = (
    (_frame(sentiment_score=[0.5] * 60, fh_composite_score=[80.0] * 39 + [60.0] * 21),),
    (_frame(news_sentiment_score=[0.5] * 60, fh_composite_score=[80.0] * 39 + [60.0] * 21),),
    (_frame(sentiment_score=[-0.5] * 60, fh_composite_score=[80.0] * 39 + [60.0] * 21),),
    (_frame(sentiment_score=[0.5] * 60, fh_composite_score=[60.0] * 39 + [80.0] * 21),),
    (_frame(fh_composite_score=[50.0] * 60),),
)

DECAY_CONTRACT = Contract(
    name="_competitive_decay", requires=None, ensures=_ensures_decay, cases=_DECAY_CASES
)
GAP_CONTRACT = Contract(
    name="_sentiment_reality_gap", requires=None, ensures=_ensures_gap, cases=_GAP_CASES
)


def test_the_two_contracts_hold():
    assert DECAY_CONTRACT.check(_competitive_decay) == len(_DECAY_CASES)
    assert GAP_CONTRACT.check(_sentiment_reality_gap) == len(_GAP_CASES)


def test_the_three_competitive_signals_sum_with_their_scales():
    assert (
        abs(
            float(_competitive_decay(_frame(competitive_pressure_index=[0.5] * 60)).iloc[-1]) - 25.0
        )
        < 1e-9
    )
    assert (
        abs(
            float(_competitive_decay(_frame(competitive_pressure_index=[1.0] * 60)).iloc[-1]) - 50.0
        )
        < 1e-9
    )
    rank = _competitive_decay(_frame(peer_composite_rank=[10.0] * 39 + [5.0] * 21))
    assert abs(float(rank.iloc[-1]) - 10.0) < 1e-9
    squeeze = _competitive_decay(_frame(operating_margin=[0.3] * 39 + [0.1] * 21))
    assert abs(float(squeeze.iloc[-1]) - 20.0) < 1e-9
    assert _competitive_decay(_frame(x=[1.0] * 60)).isna().all()


def test_the_sentiment_gap_reads_the_canonical_column_and_its_alias():
    """The R112-era dead-code defect: `news_sentiment_score` alone was all-NaN."""
    canonical = _sentiment_reality_gap(
        _frame(sentiment_score=[0.5] * 60, fh_composite_score=[80.0] * 39 + [60.0] * 21)
    )
    assert abs(float(canonical.iloc[-1]) - 50.0) < 1e-9, canonical.iloc[-1]
    legacy = _sentiment_reality_gap(
        _frame(news_sentiment_score=[0.5] * 60, fh_composite_score=[80.0] * 39 + [60.0] * 21)
    )
    assert abs(float(legacy.iloc[-1]) - 50.0) < 1e-9, "the legacy alias was not accepted"


def test_negative_sentiment_and_rising_health_score_zero():
    negative = _sentiment_reality_gap(
        _frame(sentiment_score=[-0.5] * 60, fh_composite_score=[80.0] * 39 + [60.0] * 21)
    )
    assert float(negative.iloc[-1]) == 0.0
    rising = _sentiment_reality_gap(
        _frame(sentiment_score=[0.5] * 60, fh_composite_score=[60.0] * 39 + [80.0] * 21)
    )
    assert float(rising.iloc[-1]) == 0.0


def test_no_sentiment_data_is_nan():
    assert _sentiment_reality_gap(_frame(fh_composite_score=[50.0] * 60)).isna().all()


def test_the_contract_refuses_a_body_that_reads_only_the_legacy_sentiment_name():
    def legacy_only(df: pd.DataFrame) -> pd.Series:
        """The pre-fix body: reads `news_sentiment_score`, which nothing produces."""
        sentiment = df.get("news_sentiment_score", pd.Series(np.nan, index=df.index))
        fh_composite = df.get("fh_composite_score", pd.Series(np.nan, index=df.index))
        has_data = sentiment.notna() & fh_composite.notna()
        delta = fh_composite - fh_composite.shift(21)
        raw = (sentiment.clip(lower=0) * (-delta).clip(lower=0) * 5.0).clip(0.0, 100.0)
        return raw.where(has_data, other=np.nan)

    frame = _frame(sentiment_score=[0.5] * 60, fh_composite_score=[80.0] * 39 + [60.0] * 21)
    try:
        GAP_CONTRACT.check(legacy_only)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the legacy-only body.
        pass
    else:
        raise AssertionError("the clause accepted a body that reads only the legacy column")
    assert not _ensures_gap((frame,), {}, legacy_only(frame)), (
        "the clause accepted an all-NaN series for a canonical cache"
    )
