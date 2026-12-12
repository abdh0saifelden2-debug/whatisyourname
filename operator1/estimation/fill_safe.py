"""Fill helpers that cannot reach backwards in time.

## Why this exists

``ffill().bfill()`` is the usual way to prepare a feature matrix, and it looks
harmless: forward-fill carries the last known value forward, then backward-fill
tidies up the remaining holes. The problem is exactly what that tidying does. If
a column has no value until row 30, ``bfill`` copies row 30's value back onto
rows 0-29 -- values that did not exist yet. For a point-in-time pipeline that is
look-ahead, and it is silent.

Measured on the real archived cache
(``cache/kaggle/.../M_cache.parquet``, 24 monthly rows x 342 columns), **27
columns have a leading gap**, and some are severe: ``benchmark_return_1d`` and
``sector_leader_SMH`` are first valid on the *last* row, ``momentum_12_1`` a
year after the frame starts. ``sma_200`` and ``macd_signal`` start a month late.
Any ``bfill`` over those columns invents up to 23 rows of history.

The three cases behave differently, which is the whole point:

===============  ==========================  =========================
layout           ``ffill().bfill()``          :func:`ffill_bfill_within`
===============  ==========================  =========================
leading gap      fills rows before the 1st   leaves them NaN
mid-frame gap    fills from the next value   same
trailing gap     unaffected (ffill covers)   same
===============  ==========================  =========================

So this module is not a "safer approximation" -- for every case except the one
that leaks, it returns exactly what ``ffill().bfill()`` returned.

## What to use

* :func:`ffill_bfill_within` -- drop-in for ``s.ffill().bfill()``.
* :func:`ffill_bfill_frame` -- the same over a DataFrame's columns.

Neither ever writes a value at a position earlier than that column's first real
observation. That property is what makes them safe; a test pins it.
"""

from __future__ import annotations

import pandas as pd

__all__ = ["ffill_bfill_frame", "ffill_bfill_within", "leading_gap_columns"]


def ffill_bfill_within(series: pd.Series) -> pd.Series:
    """Forward-fill, then backward-fill *inside* the observed span only.

    Rows before the first real observation are left NaN rather than filled from
    the future. Every other row matches ``series.ffill().bfill()`` exactly.

    Parameters
    ----------
    series:
        A single column, typically one feature of a daily cache.

    Returns
    -------
    pd.Series
        Same index and name; values before the first observation stay NaN.
    """
    forward = series.ffill()
    first = forward.first_valid_index()
    if first is None:
        # Entirely empty: nothing to fill, and nothing to invent.
        return forward
    out = forward.copy()
    # Backward-fill only at/after the first real value, so the fill can never
    # reach behind the data.
    out.loc[first:] = forward.loc[first:].bfill()
    return out


def ffill_bfill_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Apply :func:`ffill_bfill_within` to every column of *frame*."""
    if frame.empty:
        return frame.copy()
    return frame.apply(ffill_bfill_within)


def leading_gap_columns(frame: pd.DataFrame) -> list[str]:
    """Columns whose first value is not at the first row.

    These are the ones ``ffill().bfill()`` would have backfilled from the
    future, so they are the ones worth reporting when auditing a cache.
    """
    if frame.empty:
        return []
    first_row = frame.iloc[0]
    return [col for col in frame.columns if pd.isna(first_row[col]) and frame[col].notna().any()]
