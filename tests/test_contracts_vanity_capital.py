"""R342: hundred-and-seventh contract -- `vanity._capital_misallocation`, the three
balance-sheet signals and the growth offset that cancels the leverage one.

The docstring states the three signals verbatim:

    Score logic:
    - Debt trending up while liquidity score declining.
    - Paying dividends while solvency is critical (< 30).
    - Net debt to EBITDA rising above 4x without revenue growth.

    Returns 0-100 score; NaN where inputs missing.

Measured and pinned:

* **signal 2** is a flat **40 points** when `dividends_paid` is non-zero AND
  `fh_solvency_score < 30` (measured 40.0); it is **0** when solvency is healthy (50) or
  when no dividend is paid;
* **signal 3** is `(net_debt_to_ebitda - 4.0) * 10` **minus** a growth offset
  (`rev_growth.clip(0) * 100`) -- 6x leverage with **flat revenue scores 20.0**, and the
  same 6x with a **rising revenue series scores 0.0** because the offset exceeds the
  excess;
* the score is **bounded in [0, 100]** and is **NaN when no signal had data**;
* the growth offset uses `get_periods_per_year()` (**252** daily periods) as the
  pct-change window, so a 60-row fixture never sees a growth offset -- measured: the
  offset only appears from 253 rows onward.

**The discriminating case is the growth offset.** A body that scored `(leverage - 4) *
10` without subtracting the growth offset still returns a 0-100 series and would give a
**growing company the same 20.0 as a flat one** -- the docstring's "WITHOUT revenue
growth" is the rule. The clause pins the zero for the growing case.

NOT pinned here: signal 1's debt/liquidity delta formula (it reads two optional score
columns), the other components, and the composite weights.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.vanity import _capital_misallocation
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=60, freq="D")
_LONG_INDEX = pd.date_range("2020-01-01", periods=400, freq="D")
_GROWTH = pd.Series(np.linspace(50.0, 200.0, 400), index=_LONG_INDEX)
_FLAT = pd.Series(np.full(400, 100.0), index=_LONG_INDEX)


def _frame(**columns: list[float]) -> pd.DataFrame:
    return pd.DataFrame(columns, index=_INDEX)


def _long_frame(**columns: list[float]) -> pd.DataFrame:
    return pd.DataFrame(columns, index=_LONG_INDEX)


def _ensures_capital(args, _kwargs, result) -> bool:
    df = args[0]
    if not isinstance(result, pd.Series):
        return False
    if len(result) != len(df) or not result.index.equals(df.index):
        return False
    finite = result.dropna()
    if not bool(finite.between(0.0, 100.0).all()):
        return False
    # THE RULE: signal 2 is exactly 40 points, and only while solvency is critical
    dividends = df.get("dividends_paid")
    solvency = df.get("fh_solvency_score")
    if dividends is not None and solvency is not None and dividends.notna().any():
        critical = (dividends.abs() > 1e-12) & (solvency < 30.0)
        if bool(critical.any()) and float(result[critical].min()) < 40.0:
            return False
    # THE RULE: the growth offset cancels the leverage excess
    nd_ebitda = df.get("net_debt_to_ebitda")
    revenue = df.get("revenue")
    if nd_ebitda is not None and revenue is not None and nd_ebitda.notna().any():
        from operator1.freq_constants import get_periods_per_year

        excess = (nd_ebitda - 4.0).clip(lower=0) * 10.0
        growth = revenue.pct_change(get_periods_per_year(), fill_method=None).clip(-1, 1).fillna(0)
        offset = growth.clip(lower=0) * 100.0
        # where the offset fully cancels the excess, the score must be 0
        cancelled = (offset >= excess) & nd_ebitda.notna() & (excess > 0)
        if bool(cancelled.any()) and bool((result[cancelled].dropna() != 0.0).any()):
            return False
    return True


_CAPITAL_CASES = (
    (_frame(dividends_paid=[1.0] * 60, fh_solvency_score=[10.0] * 60),),
    (_frame(dividends_paid=[1.0] * 60, fh_solvency_score=[50.0] * 60),),
    (_frame(dividends_paid=[0.0] * 60, fh_solvency_score=[10.0] * 60),),
    (_frame(net_debt_to_ebitda=[6.0] * 60, revenue=[100.0] * 60),),
    (_long_frame(net_debt_to_ebitda=[6.0] * 400, revenue=_FLAT),),
    (_long_frame(net_debt_to_ebitda=[6.0] * 400, revenue=_GROWTH),),
    (_frame(x=[1.0] * 60),),
)

CAPITAL_CONTRACT = Contract(
    name="_capital_misallocation", requires=None, ensures=_ensures_capital, cases=_CAPITAL_CASES
)


def test_the_capital_contract_holds():
    assert CAPITAL_CONTRACT.check(_capital_misallocation) == len(_CAPITAL_CASES)


def test_dividends_while_solvency_is_critical_score_forty():
    critical = _capital_misallocation(
        _frame(dividends_paid=[1.0] * 60, fh_solvency_score=[10.0] * 60)
    )
    assert abs(float(critical.iloc[-1]) - 40.0) < 1e-9, critical.iloc[-1]
    healthy = _capital_misallocation(
        _frame(dividends_paid=[1.0] * 60, fh_solvency_score=[50.0] * 60)
    )
    assert float(healthy.iloc[-1]) == 0.0
    no_div = _capital_misallocation(
        _frame(dividends_paid=[0.0] * 60, fh_solvency_score=[10.0] * 60)
    )
    assert float(no_div.iloc[-1]) == 0.0


def test_excessive_leverage_without_growth_scores_twenty():
    flat = _capital_misallocation(_long_frame(net_debt_to_ebitda=[6.0] * 400, revenue=_FLAT))
    assert abs(float(flat.iloc[-1]) - 20.0) < 1e-9, flat.iloc[-1]


def test_the_growth_offset_cancels_the_leverage_signal():
    """The docstring's 'WITHOUT revenue growth' -- a growing company scores 0."""
    growing = _capital_misallocation(_long_frame(net_debt_to_ebitda=[6.0] * 400, revenue=_GROWTH))
    assert float(growing.iloc[-1]) == 0.0, (
        f"a growing company scored {growing.iloc[-1]} for the same leverage as a flat one"
    )


def test_no_signal_data_is_nan():
    assert _capital_misallocation(_frame(x=[1.0] * 60)).isna().all()


def test_the_contract_refuses_a_body_that_omits_the_growth_offset():
    def no_offset(df: pd.DataFrame) -> pd.Series:
        """The pre-contract shortcut: `(leverage - 4) * 10` with no growth offset."""
        nd_ebitda = df.get("net_debt_to_ebitda", pd.Series(np.nan, index=df.index))
        score = ((nd_ebitda - 4.0).clip(lower=0) * 10.0).clip(0.0, 100.0)
        return score.where(nd_ebitda.notna(), other=np.nan)

    frame = _long_frame(net_debt_to_ebitda=[6.0] * 400, revenue=_GROWTH)
    try:
        CAPITAL_CONTRACT.check(no_offset)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the offset-free body.
        pass
    else:
        raise AssertionError("the clause accepted a body with no growth offset")
    assert not _ensures_capital((frame,), {}, no_offset(frame)), (
        "the clause accepted 20.0 for a growing company"
    )
