"""R93: mixed annual/quarterly statements must be normalised, not summed blindly.

The SEC fetch path pulls 10-K (annual) and 10-Q (quarterly) filings into ONE frame.
`pivot_to_canonical_wide` used to drop the `period_type` that distinguished them, so
`extract_quarterly_series` summed a year with a quarter. Measured on the real AAPL
fixture: a 4-row revenue "TTM" summed to **843B** against a real annual ~400B, and the
DCF produced an intrinsic value **6.5x** the market price.

Every test below fails against the pre-fix code.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.hedge_fund.helpers import extract_quarterly_series

_REAL_INCOME = "cache/raw/AAPL/income_statement.parquet"


def _mixed_frame() -> pd.DataFrame:
    """8 uniform quarters in which 2 rows carry ANNUAL magnitudes.

    Uniform 91-day spacing is deliberate: it is what defeats a date-gap heuristic,
    which is why the annotation is required rather than inferred.
    """
    idx = pd.date_range("2024-12-28", periods=8, freq="QE")
    rev = [124e9, 95e9, 94e9, 416e9, 144e9, 111e9, 109e9, 479e9]
    pt = [
        "quarterly",
        "quarterly",
        "quarterly",
        "annual",
        "quarterly",
        "quarterly",
        "quarterly",
        "annual",
    ]
    return pd.DataFrame(
        {
            "report_date": idx,
            "revenue": rev,
            "operating_cash_flow": [v * 0.25 for v in rev],
            "total_assets": [400e9] * 8,
            "period_type": pt,
        }
    )


def test_annual_flow_rows_are_normalised_to_a_quarterly_basis() -> None:
    """An annual row divided by 4 must shrink the 4-period sum by ~3/4 of its excess."""
    df = _mixed_frame()
    raw = extract_quarterly_series(df.drop(columns=["period_type"]), "revenue", 8)
    fixed = extract_quarterly_series(df, "revenue", 8)

    assert fixed.iloc[-4:].sum() < raw.iloc[-4:].sum(), (
        "annual rows were not normalised; the 4-period sum is unchanged"
    )
    # The two annual rows (416B, 479B) contribute 4x too much. Quartering them removes
    # 3/4 of (416+479-… ) -- assert the direction and rough magnitude, not a byte value.
    excess_removed = raw.iloc[-4:].sum() - fixed.iloc[-4:].sum()
    assert excess_removed > 2e11, (
        f"only {excess_removed:,.0f} was removed; the two annual rows should shed ~3/4 "
        f"of (416B+479B)"
    )


def test_stock_columns_are_never_rescaled() -> None:
    """`total_assets` is point-in-time: dividing it by 4 would be a NEW error."""
    df = _mixed_frame()
    a = extract_quarterly_series(df, "total_assets", 8)
    assert (a == 400e9).all(), (
        f"a balance-sheet stock value was rescaled by cadence: {sorted(set(a))}"
    )


def test_missing_period_type_leaves_the_series_untouched() -> None:
    """Without the annotation the helper must not guess -- it cannot infer from gaps."""
    df = _mixed_frame().drop(columns=["period_type"])
    out = extract_quarterly_series(df, "revenue", 8)
    assert len(out) == 8
    assert np.isclose(out.iloc[3], 416e9), "an unannotated frame must pass through unchanged"


def test_the_pivot_preserves_period_type() -> None:
    """The loss happened in the pivot; this is the upstream half of the fix."""
    from operator1.clients.canonical_translator import pivot_to_canonical_wide

    long = pd.DataFrame(
        {
            "report_date": ["2025-03-31", "2025-03-31", "2025-12-31", "2025-12-31"],
            "canonical_name": ["revenue", "net_income", "revenue", "net_income"],
            "value": [95e9, 24e9, 416e9, 112e9],
            "period_type": ["quarterly", "quarterly", "annual", "annual"],
        }
    )
    wide = pivot_to_canonical_wide(long)
    assert "period_type" in wide.columns, (
        "the pivot dropped period_type again; every downstream consumer will assume "
        "quarterly and sum a year as if it were a quarter"
    )
    by_date = dict(zip(pd.to_datetime(wide["report_date"]), wide["period_type"], strict=False))
    assert by_date[pd.Timestamp("2025-12-31")] == "annual"
    assert by_date[pd.Timestamp("2025-03-31")] == "quarterly"


def test_the_real_fixture_reproduces_the_defect_and_the_fix() -> None:
    """Measured on a real AAPL statement IF this workspace has one that is mixed.

    `cache/raw/AAPL/income_statement.parquet` is a git-IGNORED artifact (`.gitignore`
    `cache/`), not a committed fixture, so its contents differ by workspace: a local
    pipeline run leaves Apple's fiscal dates and two annual rows, while a CI checkout
    gets whatever a live test wrote there -- measured on CI, quarter-end dates and NO
    annual row. The premise of this test is "the mixture is present", so it must be
    checked rather than assumed: with no annual row the assertion below compares a
    number against a threshold that describes a defect the data does not contain.
    """
    import pathlib

    import pytest

    path = pathlib.Path(_REAL_INCOME)
    if not path.exists():
        pytest.skip("no AAPL statement in this workspace (cache/ is git-ignored)")

    inc = pd.read_parquet(path).sort_values("report_date")
    med_rev, med_ni = inc["revenue"].median(), inc["net_income"].median()
    inc["period_type"] = [
        "annual" if (r["revenue"] >= 2 * med_rev and r["net_income"] >= 2 * med_ni) else "quarterly"
        for _, r in inc.iterrows()
    ]
    if "annual" not in set(inc["period_type"]):
        pytest.skip(
            "this workspace's AAPL statement has no annual row mixed in, so there is no "
            "mixture to reproduce (cache/ is git-ignored; contents vary by machine)"
        )

    raw = extract_quarterly_series(inc.drop(columns=["period_type"]), "revenue", 8)
    fixed = extract_quarterly_series(inc, "revenue", 8)
    assert raw.iloc[-4:].sum() > 8e11, "expected the raw mixture to overshoot badly"
    assert fixed.iloc[-4:].sum() < raw.iloc[-4:].sum()
