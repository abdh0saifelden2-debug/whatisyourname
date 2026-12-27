"""R82: `_compute_real_activities_manipulation` must actually run and measure.

Three defects made this method return all-None on every call since it was written:
  1. `ta_safe.reciprocal()` -- no such method on a pandas Series (AttributeError, always).
  2. `residuals[-1]` on an (n,1) array -- TypeError, always.
  3. no degrees-of-freedom floor, so n=k+1 saturated the OLS and reported a machine-epsilon
     residual as a measured one.
Each test below fails against the pre-fix code.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.hedge_fund.accruals_forensics import _compute_real_activities_manipulation


def _frames(n: int, ocf_last: float | None = None):
    idx = pd.date_range("2021-03-31", periods=n, freq="QE")
    rev = np.linspace(4e5, 6e5, n)
    ocf = np.full(n, 8e4)
    if ocf_last is not None:
        ocf[-1] = ocf_last
    mk = lambda d: pd.DataFrame(d, index=idx).reset_index(names="report_date")  # noqa: E731
    income = mk(
        {
            "revenue": rev,
            "cost_of_revenue": rev * 0.6,
            "sga_expenses": np.full(n, 5e4),
            "rd_expenses": np.full(n, 1e4),
        }
    )
    balance = mk(
        {"total_assets": np.linspace(1e6, 1.2e6, n), "inventory": np.linspace(7e4, 9e4, n)}
    )
    cashflow = mk({"operating_cash_flow": ocf})
    return income, balance, cashflow


def test_the_method_runs_at_all() -> None:
    """Pre-fix this returned all None because `Series.reciprocal()` raised on EVERY call."""
    out = _compute_real_activities_manipulation(*_frames(12))
    assert out["abnormal_cfo"] is not None, (
        "abnormal_cfo is None; the regression did not run. Pre-fix the cause was "
        "`ta_safe.reciprocal()` (no such pandas method) plus float() on a 2-D residual."
    )


def test_a_cfo_collapse_yields_a_negative_residual() -> None:
    """The measured residual must be SIGNED: a real CFO collapse is negative, not ~0."""
    out = _compute_real_activities_manipulation(*_frames(12, ocf_last=-2e5))
    assert out["abnormal_cfo"] is not None
    assert out["abnormal_cfo"] < 0, (
        f"a -200k CFO collapse produced abnormal_cfo={out['abnormal_cfo']!r}; it must be negative"
    )


def test_each_regression_declines_when_its_own_df_would_be_too_small() -> None:
    """The floor is PER REGRESSION, because each uses a different k.

    At n=6: regression 1 (k=3) has df=2 and runs; regression 2 (k=4) has df=1 and must
    decline; regression 3 (k=2) has df=3 and runs. Asserting "everything is None" would be
    as wrong as asserting "everything is measured" -- the earlier version of this test made
    exactly that mistake and was corrected here rather than the code being loosened to match it.
    """
    out = _compute_real_activities_manipulation(*_frames(6))
    assert out["abnormal_production"] is None, (
        f"4 regressors on 6 rows leaves df=1; abnormal_production must decline, got {out}"
    )
    assert out["abnormal_cfo"] is not None, "3 regressors on 6 rows leaves df=2 and must run"
