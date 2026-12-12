"""Tests for the leading-gap-safe fill helpers.

``ffill().bfill()`` silently backfills a column's missing head with its first
later value. On the real archived cache, 27 of 342 columns have such a head --
``benchmark_return_1d`` and ``sector_leader_SMH`` are first valid on the very
last row, ``momentum_12_1`` a year in. The tests here pin that the replacement
cannot do that, while being byte-identical everywhere else.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.estimation.fill_safe import (
    ffill_bfill_frame,
    ffill_bfill_within,
    leading_gap_columns,
)


def test_leading_gap_is_not_filled_from_the_future():
    """The whole point: a head with no data must stay empty."""
    s = pd.Series([np.nan] * 5 + list(range(5)), dtype=float)

    out = ffill_bfill_within(s)

    assert out.iloc[:5].isna().all(), "backfilled a head from a later value"
    assert out.iloc[5:].tolist() == [0.0, 1.0, 2.0, 3.0, 4.0]


def test_mid_frame_gap_matches_the_naive_fill():
    """A hole *between* observations must still be filled, as before."""
    s = pd.Series([1.0, 2.0, np.nan, np.nan, 5.0], dtype=float)

    assert ffill_bfill_within(s).equals(s.ffill().bfill())


def test_trailing_gap_matches_the_naive_fill():
    """A tail is covered by ffill either way."""
    s = pd.Series([1.0, 2.0, np.nan, np.nan], dtype=float)

    assert ffill_bfill_within(s).equals(s.ffill().bfill())


def test_fully_empty_stays_empty():
    """Nothing to fill, and nothing to invent."""
    s = pd.Series([np.nan] * 4, dtype=float)
    assert ffill_bfill_within(s).isna().all()


def test_all_present_is_unchanged():
    s = pd.Series([1.0, 2.0, 3.0], dtype=float)
    assert ffill_bfill_within(s).tolist() == [1.0, 2.0, 3.0]


def test_frame_helper_respects_each_column_independently():
    """Two columns with different first values must not borrow from each other."""
    frame = pd.DataFrame(
        {
            "early": [1.0, 2.0, 3.0, 4.0],
            # first real value at row 3: rows 0-2 must stay NaN
            "late": [np.nan, np.nan, np.nan, 9.0],
        }
    )

    out = ffill_bfill_frame(frame)

    assert out["late"].iloc[:3].isna().all()
    assert out["late"].iloc[3] == 9.0
    assert out["early"].tolist() == [1.0, 2.0, 3.0, 4.0]


def test_leading_gap_columns_reports_only_real_heads():
    frame = pd.DataFrame(
        {
            "full": [1.0, 2.0, 3.0],
            "late": [np.nan, np.nan, 5.0],
            "empty": [np.nan, np.nan, np.nan],
            "starts_second": [np.nan, 2.0, 3.0],
        }
    )

    got = set(leading_gap_columns(frame))

    # `empty` has no values at all, so it is not a filled-from-future risk.
    assert got == {"late", "starts_second"}


def test_no_site_still_uses_naive_bfill_in_estimation():
    """Guard against a regression reintroducing ``ffill().bfill()``.

    The estimation modules are the ones that build feature matrices straight
    from the daily cache, where leading gaps are common (27 of 342 columns
    measured), so they must use the safe helper.
    """
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "operator1" / "estimation"
    # frequency_interpolator is exempt: its output is clamped by the caller with
    # clamp_pre_public, and it is no longer reachable from the daily merge.
    # fill_safe.py defines the replacement and documents the old pattern.
    exempt = {"frequency_interpolator.py", "fill_safe.py"}
    offenders = [
        f"{path.name}:{i}"
        for path in root.glob("*.py")
        if path.name not in exempt
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if ".ffill().bfill()" in line
    ]
    assert not offenders, f"naive ffill().bfill() still present: {offenders}"
