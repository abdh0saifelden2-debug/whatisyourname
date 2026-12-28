"""R469: two-hundred-and-sixty-first contract -- `operator1.hedge_fund.helpers.
extract_yoy_changes` and `get_cache_latest`.

(The R358 contract in `test_contracts_hedge_fund_helpers.py` pins
`compute_rolling_slope`, `safe_divide` and `normalize_score`; this file pins the
two remaining P&L helpers.)

`extract_yoy_changes(df, column, n_periods=8, date_col="report_date")`:
`extract_quarterly_series(df, column, n_periods=n_periods + 4)` then, when the
series has **at least 5** values, `pct_change(periods=4, fill_method=None)
.dropna()` (the 4-period lag = the same quarter last year); a shorter series or
a missing column -> an empty float Series.

`get_cache_latest(cache, column)`: `None` when the cache is None/empty, the
column is absent, no value survives `dropna()`, or the latest is NaN/inf;
otherwise the **last non-NaN value** as a float.

Measured and pinned:

* a 12-quarter revenue frame (100, 110, ..., 157.3, each year +10%) ->
  `pct_change(4)` of **[0.1]** on every row, indexed from **2021-03-31**
  (the first row with a 4-period lag), 8 values;
* a 3-row frame -> `[]` (empty float Series); a missing column -> `[]`;
* `get_cache_latest`: the last value **157.3**; a missing column -> None; an
  empty frame -> None; an all-NaN column -> None; a trailing NaN
  ([1.0, 2.0, nan]) -> **2.0**; an `inf` latest -> **None**.

**Discriminating cases:** the 4-period lag and its dated index, the `< 5` empty
fallback, and the last-non-NaN/inf rule in `get_cache_latest`.

NOT pinned here: `extract_quarterly_series` and the rest of the module.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.hedge_fund.helpers import extract_yoy_changes, get_cache_latest

_DATES = pd.to_datetime(
    [
        "2020-03-31",
        "2020-06-30",
        "2020-09-30",
        "2020-12-31",
        "2021-03-31",
        "2021-06-30",
        "2021-09-30",
        "2021-12-31",
        "2022-03-31",
        "2022-06-30",
        "2022-09-30",
        "2022-12-31",
    ]
)
_DF = pd.DataFrame(
    {
        "report_date": _DATES,
        "revenue": [100, 110, 120, 130, 110, 121, 132, 143, 121, 133.1, 145.2, 157.3],
    }
)
_SHORT = _DF.head(3)
_CACHE = pd.DataFrame({"a": [1.0, 2.0, 3.0]})
_TRAILING = pd.DataFrame({"a": [1.0, 2.0, np.nan]})
_ALLNAN = pd.DataFrame({"a": [np.nan, np.nan]})
_INF = pd.DataFrame({"a": [1.0, np.inf]})


def _yoy_matches(result: pd.Series, df, column: str) -> bool:
    if df is _DF and column == "revenue":
        if len(result) != 8:
            return False
        if not all(abs(float(v) - 0.1) < 1e-9 for v in result):
            return False
        return str(result.index[0])[:10] == "2021-03-31"
    return len(result) == 0 and result.dtype == np.float64


_YOY_CONTRACT = Contract(
    name="extract_yoy_changes",
    requires=None,
    ensures=lambda args, _kwargs, result: _yoy_matches(result, args[0], args[1]),
    cases=((_DF, "revenue"), (_SHORT, "revenue"), (_DF, "nope")),
)

_GCL_EXPECTED = {
    id(_CACHE): 3.0,
    id(_TRAILING): 2.0,
    id(_ALLNAN): None,
    id(_INF): None,
}

_GCL_CONTRACT = Contract(
    name="get_cache_latest",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _GCL_EXPECTED.get(id(args[0])),
    cases=((_CACHE, "a"), (_TRAILING, "a"), (_ALLNAN, "a"), (_INF, "a")),
)


def test_the_yoy_contract_holds():
    assert _YOY_CONTRACT.check(extract_yoy_changes) == 3


def test_the_yoy_values_and_index():
    r = extract_yoy_changes(_DF, "revenue")
    assert len(r) == 8
    assert all(abs(float(v) - 0.1) < 1e-9 for v in r)
    assert str(r.index[0])[:10] == "2021-03-31"


def test_the_yoy_short_and_missing_column():
    assert len(extract_yoy_changes(_SHORT, "revenue")) == 0
    assert len(extract_yoy_changes(_DF, "nope")) == 0


def test_the_gcl_contract_holds():
    assert _GCL_CONTRACT.check(get_cache_latest) == 4


def test_the_gcl_values():
    assert get_cache_latest(_CACHE, "a") == 3.0
    assert get_cache_latest(_TRAILING, "a") == 2.0
    assert get_cache_latest(_ALLNAN, "a") is None
    assert get_cache_latest(_INF, "a") is None


def test_the_gcl_missing_and_empty():
    assert get_cache_latest(_CACHE, "nope") is None
    assert get_cache_latest(pd.DataFrame(), "a") is None
    assert get_cache_latest(None, "a") is None


def test_the_contract_refuses_the_first_value_mutation():
    def first_value(cache: pd.DataFrame, column: str):
        """Bad: returns the FIRST non-NaN value instead of the last."""
        if cache is None or cache.empty or column not in cache.columns:
            return None
        series = cache[column].dropna()
        if series.empty:
            return None
        return float(series.iloc[0])

    got = first_value(_CACHE, "a")
    assert got != get_cache_latest(_CACHE, "a")
    try:
        _GCL_CONTRACT.check(first_value)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the first value.
        pass
    else:
        raise AssertionError("the clause accepted the first value")


def test_the_contract_refuses_the_one_period_lag_mutation():
    def one_period(
        df: pd.DataFrame,
        column: str,
        n_periods: int = 8,
        date_col: str = "report_date",
    ):
        """Bad: pct_change(1) instead of the 4-period (year-over-year) lag."""
        from operator1.hedge_fund.helpers import extract_quarterly_series

        series = extract_quarterly_series(df, column, n_periods=n_periods + 4, date_col=date_col)
        if len(series) < 5:
            return pd.Series(dtype=float)
        return series.pct_change(periods=1, fill_method=None).dropna()

    got = one_period(_DF, "revenue")
    real = extract_yoy_changes(_DF, "revenue")
    assert len(got) != len(real)
    try:
        _YOY_CONTRACT.check(one_period)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the 1-period lag.
        pass
    else:
        raise AssertionError("the clause accepted the 1-period lag")
