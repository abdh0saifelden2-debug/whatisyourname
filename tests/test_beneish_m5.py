"""R83: the Beneish M5 score must be computable from real statements.

It never was: the DSRI leg read `receivables` from `income_df`, where the column does not
exist, so `_dsri` stayed None and the `if _dsri is not None and _sgi is not None` guard was
always false. Each test below fails against the pre-fix signature (no `balance_df`).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.hedge_fund.earnings_smoothing import compute_earnings_smoothing
from operator1.models.financial_health import FinancialHealthResult


def _statements(n: int = 8):
    idx = pd.date_range("2023-03-31", periods=n, freq="QE")
    rev = np.linspace(4.0e5, 5.6e5, n)
    income = pd.DataFrame(
        {
            "revenue": rev,
            "net_income": rev * 0.12,
            "gross_profit": rev * 0.40,
            "cost_of_revenue": rev * 0.60,
            "sga_expenses": np.full(n, 4e4),
            "rd_expenses": np.full(n, 1e4),
        },
        index=idx,
    ).reset_index(names="report_date")
    # receivables GROW faster than revenue -> DSRI > 1 -> a real M5 signal
    balance = pd.DataFrame(
        {"total_assets": np.linspace(1e6, 1.3e6, n), "receivables": np.linspace(4e4, 1.2e5, n)},
        index=idx,
    ).reset_index(names="report_date")
    cashflow = pd.DataFrame({"operating_cash_flow": rev * 0.10}, index=idx).reset_index(
        names="report_date"
    )
    return income, balance, cashflow


def test_m5_is_computed_when_the_balance_sheet_is_supplied() -> None:
    """Pre-fix this returned None because DSRI could never be derived."""
    inc, bal, cf = _statements()
    fh = FinancialHealthResult()
    fh.beneish_m.m_score = -2.5
    out = compute_earnings_smoothing(inc, cf, None, fh, balance_df=bal)
    assert out.beneish_m5_score is not None, (
        "M5 is None; the DSRI leg could not read `receivables`. They are a balance-sheet item."
    )
    assert -8.0 < out.beneish_m5_score < 2.0, f"implausible M5: {out.beneish_m5_score}"


def test_omitting_the_balance_sheet_still_works_and_returns_none() -> None:
    """Backward compatibility: callers that pass no balance_df must not crash."""
    inc, _bal, cf = _statements()
    out = compute_earnings_smoothing(inc, cf, None, None)
    assert out.beneish_m5_score is None  # no fh_result at all -> nothing to compare against


def test_m5_is_judged_on_its_own_scale_not_m8s_threshold() -> None:
    """M5 and M8 have incomparable scales; the agreement flag must reflect that.

    Pre-fix both legs used M8's -2.22 on their own raw score. Since the M5 raw score is
    shifted by a -6.065 intercept, a -2.22 bar on it sits at p ~= 0.098, so the M5 leg
    labelled nearly everything a manipulator and `agreement` measured the wrong thing.
    """
    inc, bal, cf = _statements()
    verdicts = {}
    for m8 in (-3.0, -2.0):  # M8 clears, then M8 flags
        fh = FinancialHealthResult()
        fh.beneish_m.m_score = m8
        out = compute_earnings_smoothing(inc, cf, None, fh, balance_df=bal)
        verdicts[m8] = out.beneish_m5_m8_agreement
    assert verdicts[-3.0] is True, "both clear -> agreement must be True"
    assert verdicts[-2.0] is False, (
        "M8 flags while M5 clears (p<0.5) -> agreement must be False. A constant result here "
        "means the M5 leg is still being judged on M8's -2.22."
    )
