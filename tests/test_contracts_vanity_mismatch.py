"""R340: hundred-and-fifth contract -- `vanity._rnd_growth_mismatch`, the first of the
five v2 components and its documented score logic.

The function's docstring states the rule in full:

    Score logic:
    - Compute R&D intensity = R&D / revenue.
    - Compute revenue growth (rolling 252-day pct change).
    - If R&D intensity > 10% AND revenue growth < 0, score scales with the magnitude
      of the mismatch.
    - Max score 100 when R&D is >20% of revenue with deeply negative growth.

    Returns 0-100 score; NaN where inputs missing.

Measured and pinned:

* the score is **in [0, 100]** wherever it is not NaN;
* **R&D intensity below the 10% threshold scores exactly 0** even when revenue is
  falling (measured: 5% R&D on a 100 -> 60 revenue series gives 0.0) -- the threshold is
  the rule, not just a scale;
* the **formula matches** `(intensity - 0.10).clip(0) * (-growth).clip(0) * 1000`,
  clipped to [0, 100] (measured 53.96 for 25% R&D on the 100 -> 60 series, identical to
  the hand computation);
* **NaN where inputs are missing**: no `rd_expenses`/`revenue` column gives all-NaN, a
  zero revenue gives all-NaN, and the **first 252 rows are NaN** because the rolling
  pct-change needs the window;
* a healthy company (5% R&D, rising revenue) scores **0.0**.

**The discriminating case is the 10% threshold.** A body that scored the product
`intensity * (-growth)` without subtracting the 0.10 threshold still returns a 0-100
series and would score **0.5** where the rule says 0.0 (5% R&D on falling revenue) --
i.e. it would flag ordinary R&D spend as vanity. The clause pins the zero.

NOT pinned here: the other four components (`_sga_bloat_v2`, `_capital_misallocation`,
`_competitive_decay`, `_sentiment_reality_gap`) and the legacy three, each of which reads
its own optional columns; and the composite weights (pinned by the vanity contract).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.vanity import _rnd_growth_mismatch
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2020-01-01", periods=300, freq="D")
_FALLING = pd.Series(np.linspace(100.0, 60.0, 300), index=_INDEX)
_RISING = pd.Series(np.linspace(60.0, 100.0, 300), index=_INDEX)


def _frame(rnd: pd.Series, revenue: pd.Series) -> pd.DataFrame:
    return pd.DataFrame({"rd_expenses": rnd, "revenue": revenue}, index=_INDEX)


def _ensures_mismatch(args, _kwargs, result) -> bool:
    df = args[0]
    if not isinstance(result, pd.Series):
        return False
    if len(result) != len(df) or not result.index.equals(df.index):
        return False
    finite = result.dropna()
    # THE RULE: the published score is bounded 0-100
    if not bool(finite.between(0.0, 100.0).all()):
        return False
    rnd = df.get("rd_expenses")
    revenue = df.get("revenue")
    if rnd is None or revenue is None:
        return bool(result.isna().all())
    # a missing input row is NaN, not 0
    inputs_ok = rnd.notna() & revenue.notna() & (revenue.abs() > 1e-9)
    if bool((result[~inputs_ok].notna()).any()):
        return False
    # THE RULE: intensity below 10% scores exactly ZERO
    intensity = (rnd / revenue).replace([np.inf, -np.inf], np.nan)
    below = inputs_ok & (intensity <= 0.10)
    return not bool((result[below].dropna() != 0.0).any())


_MISMATCH_CASES = (
    (_frame(_FALLING * 0.25, _FALLING),),
    (_frame(_FALLING * 0.05, _FALLING),),
    (_frame(_RISING * 0.05, _RISING),),
    (_frame(_RISING * 0.30, _RISING),),
    (pd.DataFrame({"x": [1.0] * 300}, index=_INDEX),),
    (_frame(pd.Series([1.0] * 300, index=_INDEX), pd.Series([0.0] * 300, index=_INDEX)),),
)

MISMATCH_CONTRACT = Contract(
    name="_rnd_growth_mismatch", requires=None, ensures=_ensures_mismatch, cases=_MISMATCH_CASES
)


def test_the_mismatch_contract_holds():
    assert MISMATCH_CONTRACT.check(_rnd_growth_mismatch) == len(_MISMATCH_CASES)


def test_the_score_is_bounded_and_matches_the_documented_formula():
    got = _rnd_growth_mismatch(_frame(_FALLING * 0.25, _FALLING))
    assert bool(got.dropna().between(0.0, 100.0).all())
    growth = _FALLING.pct_change(periods=252, fill_method=None)
    expected = (((0.25 - 0.10) * (-growth).clip(lower=0)) * 1000.0).clip(0.0, 100.0)
    assert abs(float(got.iloc[-1]) - float(expected.iloc[-1])) < 1e-9
    assert abs(float(got.iloc[-1]) - 53.96) < 0.01, got.iloc[-1]


def test_rnd_below_the_ten_percent_threshold_scores_zero_even_with_falling_revenue():
    """The discriminating rule: the threshold, not just the product."""
    got = _rnd_growth_mismatch(_frame(_FALLING * 0.05, _FALLING))
    assert float(got.iloc[-1]) == 0.0, got.iloc[-1]
    healthy = _rnd_growth_mismatch(_frame(_RISING * 0.05, _RISING))
    assert float(healthy.iloc[-1]) == 0.0


def test_the_first_252_rows_are_nan_because_the_window_is_not_filled():
    got = _rnd_growth_mismatch(_frame(_FALLING * 0.25, _FALLING))
    assert got.iloc[:252].isna().all(), "the rolling window produced a value before 252 rows"
    assert got.iloc[252:].notna().all()


def test_missing_inputs_are_nan_not_zero():
    no_cols = _rnd_growth_mismatch(pd.DataFrame({"x": [1.0] * 300}, index=_INDEX))
    assert no_cols.isna().all()
    zero_rev = _rnd_growth_mismatch(
        _frame(pd.Series([1.0] * 300, index=_INDEX), pd.Series([0.0] * 300, index=_INDEX))
    )
    assert zero_rev.isna().all(), "a zero revenue produced a score instead of NaN"


def test_the_contract_refuses_a_body_that_omits_the_ten_percent_threshold():
    def no_threshold(df: pd.DataFrame) -> pd.Series:
        """The pre-contract shortcut: `intensity * (-growth) * 1000` with no 0.10 floor."""
        rnd = df.get("rd_expenses", pd.Series(np.nan, index=df.index))
        revenue = df.get("revenue", pd.Series(np.nan, index=df.index))
        intensity = (rnd / revenue).replace([np.inf, -np.inf], np.nan)
        growth = revenue.pct_change(periods=252, fill_method=None).replace(
            [np.inf, -np.inf], np.nan
        )
        raw = (intensity.clip(lower=0) * (-growth).clip(lower=0) * 1000.0).clip(0.0, 100.0)
        ok = rnd.notna() & revenue.notna() & (revenue.abs() > 1e-9)
        return raw.where(ok, other=np.nan)

    frame = _frame(_FALLING * 0.05, _FALLING)
    try:
        MISMATCH_CONTRACT.check(no_threshold)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the threshold-free body.
        pass
    else:
        raise AssertionError("the clause accepted a body that omits the 10% threshold")
    assert not _ensures_mismatch((frame,), {}, no_threshold(frame)), (
        "the clause accepted a non-zero score for 5% R&D"
    )
