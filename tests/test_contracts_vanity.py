"""R335: hundredth contract -- `vanity`: the score label, the trend classifier and the
[0, 100] normaliser.

The module docstring states the score's shape and its null rule: "``vanity_score =
weighted_composite(components, config_weights)`` ... Returns null (not 0) when revenue is
null/zero", and the five v2 components with their config weights. The three helpers
pinned here state their own rules:

* `_assign_label(score, labels)`: "Map a vanity score to a categorical label" -- returns
  `"Unknown"` for NaN and for an empty label list, and otherwise the **first** label
  whose threshold the score does not exceed (`score <= threshold`, measured: 25.0 ->
  `low`, 25.01 -> `moderate`, 150.0 -> the last label);
* `_compute_trend(series)`: "Classify vanity score trend as rising / stable / falling.
  Uses short-term vs long-term rolling mean crossover" with `threshold = 3.0` **points**
  -- `rising` when `short - long > 3`, `falling` when `< -3`, otherwise `stable`, and a
  **NaN input position stays NaN**;
* `_normalize_score(series)`: "Clip and normalize a score series to [0, 100]" -- clips
  the input to `[0, 100]` and keeps NaN as NaN.

**The discriminating case is the trend threshold.** A body that used a **ratio** (e.g.
`short > long`) instead of a 3-point difference still returns a `rising`/`stable`/
`falling` series of the right length and would call a 0.5-point wobble a trend. The
clause pins the 3-point band.

NOT pinned here: the five component formulas (`_rnd_growth_mismatch`,
`_sga_bloat_v2`, `_capital_misallocation`, `_competitive_decay`,
`_sentiment_reality_gap`), which read many optional columns, and the config weights
(`_load_vanity_weights`, measured: rnd 0.15, sga 0.25, capital 0.30, competitive 0.15,
sentiment 0.15 -- they sum to 1.0).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.vanity import (
    _assign_label,
    _compute_trend,
    _load_vanity_weights,
    _normalize_score,
)
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=60, freq="D")
_LABELS = [(25.0, "low"), (50.0, "moderate"), (75.0, "high"), (100.0, "extreme")]
_RISING = pd.Series(np.linspace(10, 80, 60), index=_INDEX)
_FALLING = pd.Series(np.linspace(80, 10, 60), index=_INDEX)
_FLAT = pd.Series(np.full(60, 50.0), index=_INDEX)


def _ensures_label(args, _kwargs, result) -> bool:
    score = args[0]
    labels = args[1]
    if not isinstance(result, str):
        return False
    if isinstance(score, float) and np.isnan(score):
        return result == "Unknown"
    if not labels:
        return result == "Unknown"
    for threshold, label in labels:
        if score <= threshold:
            return result == label
    return result == labels[-1][1]


def _ensures_trend(args, _kwargs, result) -> bool:
    series = args[0]
    short_window = args[1] if len(args) > 1 else 21
    long_window = args[2] if len(args) > 2 else 63
    if not isinstance(result, pd.Series):
        return False
    if len(result) != len(series) or not result.index.equals(series.index):
        return False
    short_ma = series.rolling(window=short_window, min_periods=max(1, short_window // 2)).mean()
    long_ma = series.rolling(window=long_window, min_periods=max(1, long_window // 2)).mean()
    delta = short_ma - long_ma
    for i, value in enumerate(result):
        if series.isna().iloc[i]:
            if not pd.isna(value):
                return False
            continue
        # THE RULE: a 3-POINT band, not any difference
        expected = (
            "rising" if delta.iloc[i] > 3.0 else "falling" if delta.iloc[i] < -3.0 else "stable"
        )
        if value != expected:
            return False
    return True


def _ensures_normalize(args, _kwargs, result) -> bool:
    series = args[0]
    if not isinstance(result, pd.Series):
        return False
    if len(result) != len(series):
        return False
    finite = result.dropna()
    if not bool(finite.between(0.0, 100.0).all()):
        return False
    # NaN in, NaN out
    return bool(result.isna().sum() == series.isna().sum())


_SCORES = (float("nan"), 0.0, 25.0, 25.01, 50.0, 75.0, 100.0, 150.0, -5.0)
_LABEL_CASES = [*((score, _LABELS) for score in _SCORES), (10.0, [])]
_TREND_CASES = (
    (_RISING,),
    (_FALLING,),
    (_FLAT,),
    (_RISING.copy(), 10, 30),
)
_NORMALIZE_CASES = (
    (pd.Series([-50.0, 0.0, 50.0, 150.0, float("nan")]),),
    (pd.Series([0.0, 100.0]),),
)

LABEL_CONTRACT = Contract(
    name="_assign_label", requires=None, ensures=_ensures_label, cases=_LABEL_CASES
)
TREND_CONTRACT = Contract(
    name="_compute_trend", requires=None, ensures=_ensures_trend, cases=_TREND_CASES
)
NORMALIZE_CONTRACT = Contract(
    name="_normalize_score", requires=None, ensures=_ensures_normalize, cases=_NORMALIZE_CASES
)


def test_the_three_contracts_hold():
    assert LABEL_CONTRACT.check(_assign_label) == len(_LABEL_CASES)
    assert TREND_CONTRACT.check(_compute_trend) == len(_TREND_CASES)
    assert NORMALIZE_CONTRACT.check(_normalize_score) == len(_NORMALIZE_CASES)


def test_the_label_is_inclusive_at_each_threshold_and_unknown_for_nan():
    assert _assign_label(float("nan"), _LABELS) == "Unknown"
    assert _assign_label(10.0, []) == "Unknown"
    assert _assign_label(0.0, _LABELS) == "low"
    assert _assign_label(25.0, _LABELS) == "low"
    assert _assign_label(25.01, _LABELS) == "moderate"
    assert _assign_label(75.0, _LABELS) == "high"
    assert _assign_label(150.0, _LABELS) == "extreme"


def test_the_trend_uses_a_three_point_band():
    assert _compute_trend(_RISING).tail(1).iloc[0] == "rising"
    assert _compute_trend(_FALLING).tail(1).iloc[0] == "falling"
    assert _compute_trend(_FLAT).tail(1).iloc[0] == "stable"
    # a tiny difference must stay stable: the band is 3 POINTS, not any difference
    nearly_flat = pd.Series(np.linspace(50.0, 52.0, 60), index=_INDEX)
    assert _compute_trend(nearly_flat).tail(1).iloc[0] == "stable"


def test_a_nan_position_stays_nan_in_the_trend():
    series = _RISING.copy()
    series.iloc[-1] = float("nan")
    got = _compute_trend(series)
    assert pd.isna(got.iloc[-1]), "a NaN score got a trend label"


def test_the_normaliser_clips_to_the_band_and_keeps_nan():
    got = _normalize_score(pd.Series([-50.0, 0.0, 50.0, 150.0, float("nan")]))
    assert got.iloc[0] == 0.0
    assert got.iloc[2] == 50.0
    assert got.iloc[3] == 100.0
    assert pd.isna(got.iloc[4])


def test_the_config_weights_sum_to_one():
    weights = _load_vanity_weights()
    assert abs(sum(weights.values()) - 1.0) < 1e-9, weights
    assert set(weights) == {
        "rnd_mismatch",
        "sga_bloat",
        "capital_misallocation",
        "competitive_decay",
        "sentiment_gap",
    }


def test_the_contract_refuses_a_body_that_uses_a_ratio_for_the_trend():
    def ratio_trend(series: pd.Series, short_window: int = 21, long_window: int = 63) -> pd.Series:
        """The pre-contract shortcut: any positive difference is `rising`."""
        short_ma = series.rolling(window=short_window, min_periods=max(1, short_window // 2)).mean()
        long_ma = series.rolling(window=long_window, min_periods=max(1, long_window // 2)).mean()
        delta = short_ma - long_ma
        trend = pd.Series("stable", index=series.index)
        trend = trend.where(~(delta > 0), other="rising")
        trend = trend.where(~(delta < 0), other="falling")
        trend = trend.where(series.notna(), other=np.nan)
        return trend

    nearly_flat = pd.Series(np.linspace(50.0, 52.0, 60), index=_INDEX)
    try:
        TREND_CONTRACT.check(ratio_trend)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the any-difference body.
        pass
    else:
        raise AssertionError("the clause accepted a body with no 3-point band")
    assert not _ensures_trend((nearly_flat,), {}, ratio_trend(nearly_flat)), (
        "the clause accepted a 2-point wobble as a trend"
    )
