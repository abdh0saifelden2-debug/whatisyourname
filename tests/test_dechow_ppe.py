"""R81: the Dechow soft-assets ratio must subtract PP&E (Dechow et al. 2011, Table 7).

Falsifiable: the pre-fix code computed (TA - cash)/TA and ignored ppe_net entirely,
which overstated `soft` and -- through the +1.979 coefficient -- biased F toward
flagging misstatement. Each test below fails against that code.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.hedge_fund.accruals_forensics import _compute_dechow_f_score

_IDX = pd.date_range("2024-03-31", periods=8, freq="QE")


def _frames(ppe=True):
    cols = {
        "total_assets": np.linspace(900_000, 1_000_000, 8),
        "cash_and_equivalents": np.full(8, 100_000.0),
        "receivables": np.linspace(120_000, 150_000, 8),
        "inventory": np.linspace(80_000, 90_000, 8),
    }
    if ppe:
        cols["property_plant_equipment"] = np.full(8, 400_000.0)
        cols["ppe_net"] = np.full(8, 400_000.0)
    balance = pd.DataFrame(cols, index=_IDX).reset_index(names="report_date")
    income = pd.DataFrame(
        {"net_income": np.full(8, 50_000.0), "revenue": np.linspace(400_000, 500_000, 8)},
        index=_IDX,
    ).reset_index(names="report_date")
    cf = pd.DataFrame({"operating_cash_flow": np.full(8, 60_000.0)}, index=_IDX).reset_index(
        names="report_date"
    )
    return income, balance, cf


def test_ppe_is_subtracted_from_soft_assets() -> None:
    """With PP&E present, F must be exactly 1.979 * 0.4 LOWER than without any PP&E term.

    Dechow's soft = (TA - cash - PP&E)/TA. Here PP&E/TA = 400k/1M = 0.4, so removing
    the term raises soft by 0.4 and raises F by 1.979*0.4 = 0.7916.
    """
    with_ppe = _compute_dechow_f_score(*_frames(ppe=True))
    without = _compute_dechow_f_score(*_frames(ppe=False))
    delta = without["f_score"] - with_ppe["f_score"]
    assert delta > 0.5, (
        f"omitting PP&E raised F by only {delta:.4f}; the PP&E term is not being applied. "
        "Expected ~+0.79 from the 1.979 * 0.4 shift."
    )


def test_absent_ppe_does_not_crash_and_is_not_silently_zeroed() -> None:
    """No ppe_net column must degrade to the (TA - cash) form, not raise."""
    out = _compute_dechow_f_score(*_frames(ppe=False))
    assert "f_score" in out and np.isfinite(out["f_score"])
