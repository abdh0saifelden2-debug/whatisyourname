"""The interpolator's out-of-range policy is now declared, not implied.

tf-quant-finance's ``math/interpolation/linear/linear_interpolation.py`` takes
``left_slope`` and ``right_slope``, which make the out-of-range behaviour a
**declared argument** instead of a consequence of whatever fill the
implementation happens to end with.

Here the policy used to be unstated. Four separate sites in the interpolator ended
in ``.ffill().bfill()``. That *is* flat/hold extrapolation, and it is the only
policy safe for a point-in-time cache -- but nothing said so, and nothing stopped
a later edit from changing it. Extrapolating a trend backwards past the first
filing would place a value on a day the market could not have known it, which is
the exact look-ahead the rest of this codebase works to prevent.

``ExtrapolationType`` names the two policies the pipeline needs. A trend/slope
option is deliberately absent: it is easy to add and wrong here.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.steps.cache_handler import (
    ExtrapolationType,
    apply_edge_policy,
    classify_variable,
    interpolate_statement_to_frequency,
)


def _gapped() -> pd.Series:
    idx = pd.date_range("2024-01-01", periods=5)
    return pd.Series([np.nan, np.nan, 5.0, np.nan, np.nan], index=idx)


# ---------------------------------------------------------------------------
# The policy is a value, not a side effect


def test_hold_equals_the_previous_implicit_behaviour():
    """HOLD must be byte-identical to the `.ffill().bfill()` it replaced."""
    s = _gapped()
    assert s.ffill().bfill().equals(apply_edge_policy(s, ExtrapolationType.HOLD))


def test_hold_fills_both_edges_flat():
    out = apply_edge_policy(_gapped(), ExtrapolationType.HOLD)
    assert out.tolist() == [5.0, 5.0, 5.0, 5.0, 5.0]


def test_none_leaves_gaps_as_nan():
    out = apply_edge_policy(_gapped(), ExtrapolationType.NONE)
    assert out.isna().iloc[0]
    assert out.isna().iloc[-1]
    assert out.iloc[2] == 5.0, "the known value must survive"


def test_none_does_not_fill_an_interior_gap():
    """NONE means 'do not invent values', not 'fill the middle only'."""
    idx = pd.date_range("2024-01-01", periods=3)
    s = pd.Series([1.0, np.nan, 3.0], index=idx)
    out = apply_edge_policy(s, ExtrapolationType.NONE)
    assert np.isnan(out.iloc[1])


def test_a_series_with_no_gaps_is_unchanged_by_either_policy():
    s = pd.Series([1.0, 2.0, 3.0])
    for policy in ExtrapolationType:
        pd.testing.assert_series_equal(apply_edge_policy(s, policy), s)


def test_the_enum_values_are_stable_strings():
    """Config or logs may carry these; renaming would be a silent break."""
    assert ExtrapolationType.HOLD == "hold"
    assert ExtrapolationType.NONE == "none"


def test_all_nan_series_is_handled():
    s = pd.Series([np.nan, np.nan])
    assert apply_edge_policy(s, ExtrapolationType.HOLD).isna().all()
    assert apply_edge_policy(s, ExtrapolationType.NONE).isna().all()


# ---------------------------------------------------------------------------
# The end-to-end interpolator still behaves as before


def _interpolated() -> pd.DataFrame:
    idx = pd.bdate_range("2023-01-02", periods=120)
    stmt = pd.DataFrame(
        {"revenue": [100.0, 200.0], "total_assets": [1000.0, 1100.0]},
        index=pd.DatetimeIndex(["2023-01-31", "2023-03-31"]),
    )
    out, _ = interpolate_statement_to_frequency(stmt, idx, "D")
    return out


def test_stock_variable_is_held_at_the_edges():
    """A balance-sheet value must not be invented beyond the filings."""
    out = _interpolated()
    assert classify_variable("total_assets") == "stock"
    assert out["total_assets"].iloc[0] == 1000.0, "leading edge must hold the first filing"
    assert out["total_assets"].iloc[-1] == 1100.0, "trailing edge must hold the last"


def test_stock_variable_hits_its_reported_value_at_the_filing():
    out = _interpolated()
    assert out["total_assets"].loc["2023-03-31"] == 1100.0


def test_flow_variable_is_distributed_not_held():
    """Revenue is a period total, so it is spread across the period."""
    out = _interpolated()
    assert classify_variable("revenue") == "flow"
    at_filing = float(out["revenue"].loc["2023-03-31"])
    assert 0 < at_filing < 200.0, "a flow total must be spread, not held whole"


def test_the_interpolated_frame_has_no_gaps_under_hold():
    out = _interpolated()
    assert out.notna().all().all(), "HOLD is supposed to leave no NaN"


@pytest.mark.parametrize("freq", ["D", "W", "M"])
def test_edge_policy_applies_at_every_target_frequency(freq):
    idx = {
        "D": pd.bdate_range("2023-01-02", periods=120),
        "W": pd.date_range("2023-01-06", periods=20, freq="W-FRI"),
        "M": pd.date_range("2023-01-31", periods=6, freq="ME"),
    }[freq]
    stmt = pd.DataFrame(
        {"revenue": [100.0, 200.0], "total_assets": [1000.0, 1100.0]},
        index=pd.DatetimeIndex(["2023-01-31", "2023-03-31"]),
    )
    out, _ = interpolate_statement_to_frequency(stmt, idx, freq)
    assert out.notna().all().all(), f"{freq}: HOLD left gaps"
