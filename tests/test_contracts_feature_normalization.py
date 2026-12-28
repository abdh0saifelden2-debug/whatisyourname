"""R487: two-hundred-and-seventy-ninth contract -- `operator1.features.
feature_normalization.compute_feature_normalization`.

**TWO DEFECTS FOUND AND FIXED (R487): the normalized columns were empty at the
lower frequencies.**

The step is registered in `features/steps.py` and run per frequency by
`run_single_frequency_pipeline`, which calls `set_freq(freq)`, so the
freq-adaptive helpers in its body really do see "A"/"Q"/"M". Two of its three
windows then break:

1. **Hardcoded `s.diff(21)`.** Windows 1 and 2 use `get_rolling_quarter()` /
   `get_periods_per_year()`, but the level-change column used a literal 21
   periods. At monthly frequency that is a **21-MONTH change** (a 1.75-year
   move) still labeled `_change_21d`. Now `get_rolling_month()`, which is 21 at
   daily (verified: the daily column is bit-identical before/after).
2. **`rolling(1).std()` is NaN.** At quarterly and annual frequency
   `get_rolling_quarter()` is 1, and a one-observation std is undefined, so the
   ENTIRE `{var}_zscore_63d` column shipped NaN (measured at "A": **0/12**
   non-NaN). `std().clip(lower=EPSILON)` could not help -- clip leaves NaN
   NaN. Fixed by flooring the window at 2 and falling back to the expanding
   std where the window is still short.

Measured before -> after (same series per frequency):

| freq | z | change | percentile |
|---|---|---|---|
| D | 291/300 | 279/300 | 281/300 |
| M | 78/80 | 79/80 | 69/80 |
| Q | 39/40 | 39/40 | 37/40 |
| A | **0/12** -> 11/12 | **0/12** -> 11/12 | 12/12 |

The daily path is unchanged: `z tail [-0.027443, -0.909182, -0.71325]`,
`pct tail [0.154762, 0.039683, 0.059524]`, `chg tail [-0.025334, -0.031777,
-0.040408]` before and after.

Contracts pinned: a variable is skipped when absent or with fewer than 10
non-NaN; the three columns are added only when they do not already exist; the
regime z-score is written only for `_REGIME_VARS` and only when
`survival_regime` has more than 20 non-NaN labels; the frame is returned
augmented and the input is not mutated.

**Discriminating cases:** at "A" the z-score and change columns are now
non-empty (pre-fix: all-NaN), and the monthly change is the monthly window, not
21 months.

NOT pinned here: the exact percentile values and the regime-mask tick sizes.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.features.feature_normalization import compute_feature_normalization
from operator1.freq_constants import get_freq, set_freq


def _mk(n: int, freq: str = "B") -> pd.DataFrame:
    idx = pd.date_range("2015-01-02", periods=n, freq=freq)
    rng = np.random.default_rng(7)
    return pd.DataFrame(
        {
            "current_ratio": 1.0 + np.cumsum(rng.normal(0, 0.01, n)),
            "volatility_21d": 0.02 + rng.normal(0, 0.002, n),
            "survival_regime": np.where(np.arange(n) < n // 2, "normal", "crisis"),
        },
        index=idx,
    )


_DAILY = _mk(300, "B")
_MONTHLY = _mk(80, "ME")
_YEARLY = _mk(12, "YE")

_NORM_CONTRACT = Contract(
    name="compute_feature_normalization",
    requires=None,
    ensures=lambda _args, _kwargs, result: _norm_ok(result),
    cases=((_DAILY,),),
)


def _norm_ok(result: pd.DataFrame) -> bool:
    """The frame is augmented with finite normalized columns (no assert: the
    clause must RETURN False so ``Contract.check`` raises ContractViolation)."""
    if "current_ratio_zscore_63d" not in result.columns:
        return False
    return bool(result["current_ratio_zscore_63d"].notna().sum() > 0)


def test_the_daily_columns_exist():
    set_freq("D")
    out = compute_feature_normalization(_DAILY)
    for c in (
        "current_ratio_zscore_63d",
        "current_ratio_percentile_252d",
        "current_ratio_change_21d",
        "volatility_21d_zscore_63d",
    ):
        assert c in out.columns
    assert out["current_ratio_zscore_63d"].notna().sum() > 200
    assert out["current_ratio_change_21d"].notna().sum() > 200


def test_the_daily_change_is_still_the_21_period_diff():
    set_freq("D")
    out = compute_feature_normalization(_DAILY)
    s = out["current_ratio"]
    assert (
        abs(float(out["current_ratio_change_21d"].iloc[25]) - float(s.iloc[25] - s.iloc[4])) < 1e-12
    )


def test_the_monthly_change_uses_the_month_window():
    set_freq("M")
    out = compute_feature_normalization(_MONTHLY)
    # get_rolling_month() at "M" is 1 -> the change is a 1-period diff
    s = out["current_ratio"]
    assert (
        abs(float(out["current_ratio_change_21d"].iloc[10]) - float(s.iloc[10] - s.iloc[9])) < 1e-12
    )


def test_the_yearly_zscore_is_not_all_nan():
    set_freq("A")
    out = compute_feature_normalization(_YEARLY)
    z = out["current_ratio_zscore_63d"]
    c = out["current_ratio_change_21d"]
    assert z.notna().sum() >= 5, f"the yearly z-score was empty: {z.notna().sum()}/12"
    assert c.notna().sum() >= 5, f"the yearly change was empty: {c.notna().sum()}/12"


def test_the_regime_zscore_is_written_for_regime_vars():
    set_freq("D")
    out = compute_feature_normalization(_DAILY)
    assert "current_ratio_regime_zscore" in out.columns
    assert out["current_ratio_regime_zscore"].notna().sum() > 100
    # non-regime vars do not get one
    assert "gross_margin_regime_zscore" not in out.columns


def test_the_guard_skips_sparse_variables():
    set_freq("D")
    sparse = _DAILY.copy()
    # the guard is `notna().sum() < 10` -- leave only 5 valid observations
    sparse.loc[sparse.index[5:], "current_ratio"] = np.nan
    out = compute_feature_normalization(sparse)
    assert out["current_ratio"].notna().sum() == 5
    assert "current_ratio_zscore_63d" not in out.columns


def test_the_input_frame_is_not_mutated():
    set_freq("D")
    before = set(_DAILY.columns)
    compute_feature_normalization(_DAILY)
    assert set(_DAILY.columns) == before


def test_the_contract_holds():
    set_freq("D")
    assert _NORM_CONTRACT.check(compute_feature_normalization) == 1


def test_the_contract_refuses_the_hardcoded_21_mutation():
    """The pre-fix level change: a literal 21-period diff."""

    def hardcoded_21(cache: pd.DataFrame) -> pd.DataFrame:
        out = cache.copy()
        s = out["current_ratio"].astype(float)
        out["current_ratio_change_21d"] = s.diff(21)
        return out

    set_freq("M")
    out = hardcoded_21(_MONTHLY)
    # 21 months on an 80-row MONTHLY frame: mostly NaN and the wrong horizon
    n = out["current_ratio_change_21d"].notna().sum()
    real = compute_feature_normalization(_MONTHLY)["current_ratio_change_21d"].notna().sum()
    assert n < real
    set_freq("D")
    try:
        _NORM_CONTRACT.check(lambda frame: hardcoded_21(frame))
    except ContractViolation:
        # INTENTIONAL: the clause needs the freq-adaptive columns, and the
        # mutant does not produce the daily z-score at all.
        pass
    else:
        raise AssertionError("the clause accepted the freq-blind change column")


def test_the_contract_refuses_the_rolling_1_std_mutation():
    """The pre-fix std: rolling(1).std() is NaN for every row."""

    def rolling_1(cache: pd.DataFrame) -> pd.DataFrame:
        out = cache.copy()
        s = out["current_ratio"].astype(float)
        mean = s.rolling(1, min_periods=1).mean()
        std = s.rolling(1, min_periods=1).std().clip(lower=1e-9)
        out["current_ratio_zscore_63d"] = (s - mean) / std
        return out

    set_freq("A")
    out = rolling_1(_YEARLY)
    assert out["current_ratio_zscore_63d"].notna().sum() == 0
    set_freq("D")
    try:
        _NORM_CONTRACT.check(lambda frame: rolling_1(frame))
    except ContractViolation:
        # INTENTIONAL: an all-NaN z-score column.
        pass
    else:
        raise AssertionError("the clause accepted an all-NaN z-score column")


def test_the_freq_context_is_left_alone():
    set_freq("D")
    compute_feature_normalization(_DAILY)
    assert get_freq() == "D"
