"""R377: hundred-and-forty-second contract -- `prediction_ledger`'s real-observation
counter (plateau counting), the business-day target date and the effective-n cap.

The three docstrings state their rules:

    estimate_n_real_obs: "Count REAL observations behind a (possibly interpolated)
    column. Returns ``(n_real_obs, method)`` where *method* is one of: ``\"ohlcv\"`` --
    daily spine, every row is real; ``\"plateau\"`` -- interpolated column, counted as
    distinct filing values; ``\"full\"`` -- derived column that legitimately varies daily;
    ``\"empty\"`` -- column absent or unpopulated. ... Why not reuse
    ``compute_effective_sample_size`` (Kish 1965)? It is measured to be unusable here: its
    confidence weights are near-uniform, so it returns ~490 for a 504-row series backed by
    8 filings."

    derive_target_date: "Business-day target date for *horizon* after *as_of* (ISO
    strings). Returns an ISO date string, or None when the horizon is unrecognised."

    _effective_n: "Conservative cap so no metric is computed on inflated statistical power."

Measured and pinned:

* **`"ohlcv"`**: a `close` column of 10 rows counts **10**;
* **`"plateau"`**: a revenue series with 3 distinct values across 10 rows counts **3**
  (the distinct-value count, which is why the method is named plateau);
* **`"full"`**: a 10-row varying column counts **10** with method `full`;
* **`"empty"`**: a missing column, an all-NaN column and `None` cache all give **`(0,
  "empty")`**;
* **`derive_target_date`**: `("2024-01-01", "5d")` -> **2024-01-08** and `"1d"` ->
  **2024-01-02** (business days from a Monday, skipping the weekend); an **unrecognised
  horizon, a bad date string and a None date all give `None`**;
* **`_effective_n` caps at `n_rows`**: (5, 10) -> 5, (20, 10) -> **10**, a negative n -> 0,
  and `n_rows <= 0` -> 0.

**The discriminating case is the plateau count.** A body that returned the ROW count for an
interpolated column still returns an int and would report **10 real observations where
there were 3 filings** -- the "inflated statistical power" the `_effective_n` docstring
warns about, on the very metric the module exists to keep honest. The clause pins 3.

NOT pinned here: `information_coefficient_stability`, `cross_sectional_ic`, `summarise`
and the disk I/O (`read_ledger`/`append_predictions`/`rewrite_ledger`).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.monitoring.prediction_ledger import (
    _HORIZON_DAYS,
    _effective_n,
    derive_target_date,
    estimate_n_real_obs,
)

_INDEX = pd.date_range("2024-01-01", periods=10, freq="D")
_OHLCV_SET = frozenset({"open", "high", "low", "close", "volume", "adjusted_close"})
_CACHE = pd.DataFrame(
    {
        "close": [1.0] * 10,
        "revenue": [5.0] * 3 + [6.0] * 3 + [7.0] * 4,
        "varying": [float(i) for i in range(10)],
        "all_nan": [np.nan] * 10,
    },
    index=_INDEX,
)


def _ensures_n_real(args, _kwargs, result) -> bool:
    cache, variable = args[0], args[1]
    if not isinstance(result, tuple) or len(result) != 2:
        return False
    _n_real, method = result
    if method not in {"ohlcv", "plateau", "full", "empty"}:
        return False
    # THE RULE: absent or unpopulated is (0, "empty")
    if cache is None or not hasattr(cache, "columns") or variable not in cache.columns:
        return result == (0, "empty")
    series = pd.to_numeric(cache[variable], errors="coerce")
    n_present = int(series.notna().sum())
    if n_present == 0:
        return result == (0, "empty")
    # THE RULE: an OHLCV column is fully real
    if variable in _OHLCV_SET:
        return result == (n_present, "ohlcv")
    # THE RULE: a repeated-value column is counted by DISTINCT values (the plateau)
    distinct = int(series.dropna().round(12).nunique())
    if distinct < n_present:
        return result == (max(distinct, 1), "plateau")
    return result == (n_present, "full")


def _ensures_target_date(args, _kwargs, result) -> bool:
    as_of, horizon = args[0], args[1]
    days = _HORIZON_DAYS.get(str(horizon or "").strip().lower())
    # THE RULE: an unknown horizon is None
    if not days:
        return result is None
    try:
        start = pd.Timestamp(as_of)
    except (TypeError, ValueError):
        return result is None
    if pd.isna(start):
        return result is None
    rng = pd.bdate_range(start=start, periods=days + 1)
    if len(rng) <= days:
        return result is None
    return result == str(rng[days].date())


def _ensures_effective_n(args, _kwargs, result) -> bool:
    n_real, n_rows = args[0], args[1]
    if not isinstance(result, int):
        return False
    # THE RULE: clamped to [0, min(n_real, n_rows)], 0 when there are no rows
    if n_rows <= 0:
        return result == 0
    return result == int(max(0, min(int(n_real), int(n_rows))))


_N_REAL_CASES = (
    (_CACHE, "close"),
    (_CACHE, "revenue"),
    (_CACHE, "varying"),
    (_CACHE, "all_nan"),
    (_CACHE, "not_a_column"),
    (None, "close"),
)
_TARGET_CASES = (
    ("2024-01-01", "5d"),
    ("2024-01-01", "1d"),
    ("2024-01-01", "252d"),
    ("2024-01-01", "zz"),
    ("not-a-date", "5d"),
    (None, "5d"),
    ("2024-01-01", ""),
)
_EFFECTIVE_CASES = ((5, 10), (20, 10), (-1, 10), (5, 0), (0, 10))

N_REAL_CONTRACT = Contract(
    name="estimate_n_real_obs", requires=None, ensures=_ensures_n_real, cases=_N_REAL_CASES
)
TARGET_CONTRACT = Contract(
    name="derive_target_date", requires=None, ensures=_ensures_target_date, cases=_TARGET_CASES
)
EFFECTIVE_CONTRACT = Contract(
    name="_effective_n", requires=None, ensures=_ensures_effective_n, cases=_EFFECTIVE_CASES
)


def test_the_three_contracts_hold():
    assert N_REAL_CONTRACT.check(estimate_n_real_obs) == len(_N_REAL_CASES)
    assert TARGET_CONTRACT.check(derive_target_date) == len(_TARGET_CASES)
    assert EFFECTIVE_CONTRACT.check(_effective_n) == len(_EFFECTIVE_CASES)


def test_the_ohlcv_method_counts_every_row():
    assert estimate_n_real_obs(_CACHE, "close") == (10, "ohlcv")


def test_the_plateau_method_counts_the_distinct_filing_values():
    """The discriminating rule: 3 distinct values across 10 rows is 3 real observations."""
    got = estimate_n_real_obs(_CACHE, "revenue")
    assert got == (3, "plateau"), got
    assert got[0] != 10, "the plateau count fell back to the row count"


def test_the_full_method_counts_a_varying_column():
    assert estimate_n_real_obs(_CACHE, "varying") == (10, "full")


def test_the_empty_method_covers_absent_all_nan_and_no_cache():
    assert estimate_n_real_obs(_CACHE, "all_nan") == (0, "empty")
    assert estimate_n_real_obs(_CACHE, "not_a_column") == (0, "empty")
    assert estimate_n_real_obs(None, "close") == (0, "empty")


def test_the_target_date_skips_weekends_and_refuses_unknown_inputs():
    assert derive_target_date("2024-01-01", "5d") == "2024-01-08"
    assert derive_target_date("2024-01-01", "1d") == "2024-01-02"
    assert derive_target_date("2024-01-01", "252d") is not None
    assert derive_target_date("2024-01-01", "zz") is None
    assert derive_target_date("not-a-date", "5d") is None
    assert derive_target_date(None, "5d") is None
    assert derive_target_date("2024-01-01", "") is None
    assert _HORIZON_DAYS["1d"] == 1 and _HORIZON_DAYS["252d"] == 252


def test_the_effective_n_is_capped_at_the_row_count():
    assert _effective_n(5, 10) == 5
    assert _effective_n(20, 10) == 10
    assert _effective_n(-1, 10) == 0
    assert _effective_n(5, 0) == 0
    assert _effective_n(0, 10) == 0


def test_the_contract_refuses_a_body_that_counts_rows_for_an_interpolated_column():
    def rows_for_plateau(cache: pd.DataFrame, variable: str) -> tuple[int, str]:
        """The pre-contract shortcut: every present row counts as a real observation."""
        if cache is None or variable not in cache.columns:
            return (0, "empty")
        n_present = int(pd.to_numeric(cache[variable], errors="coerce").notna().sum())
        if n_present == 0:
            return (0, "empty")
        return (n_present, "ohlcv" if variable in _OHLCV_SET else "plateau")

    got = rows_for_plateau(_CACHE, "revenue")
    assert got == (10, "plateau")
    try:
        N_REAL_CONTRACT.check(rows_for_plateau)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the row-count body.
        pass
    else:
        raise AssertionError("the clause accepted the row count for an interpolated column")
    assert not _ensures_n_real((_CACHE, "revenue"), {}, got), (
        "the clause accepted 10 real observations for a 3-filing column"
    )
