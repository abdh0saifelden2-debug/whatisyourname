"""R475: two-hundred-and-sixty-seventh contract -- `operator1.features.
macro_alignment._align_yearly_to_daily` and `align_yearly_series_to_daily`.

`_align_yearly_to_daily(yearly_df, daily_index, variable_name)` maps a yearly
indicator onto a daily index by **as-of year**: for each day `t`, the value of
the latest year `<= t.year`; a day before the earliest year stays **NaN**. The
result carries `attrs["asof_year"]` (the year backing each day). Fallbacks: an
empty frame -> all-NaN; no `year`/`date` column -> all-NaN; a `date` column is
converted to year; a missing `value` column falls back to the first numeric
column; a frame that drops to no usable year -> all-NaN. The name is
`variable_name`.

`align_yearly_series_to_daily(yearly, daily_index)`: a thin wrapper over the
above for a year-indexed Series (`None` or empty -> all-NaN).

Measured and pinned (daily index 2019-06-03, 2020-01-02, 2020-12-31, 2021-06-01,
2022-03-01; years 2020 -> 1.5 and 2021 -> 2.5):

* `[nan, 1.5, 1.5, 2.5, 2.5]`, name `gdp`, `asof_year` `[nan, 2020, 2020, 2021,
  2021]`;
* an empty frame -> all-NaN named `gdp`; a frame without year/date -> all-NaN; a
  `date`-column frame (2020-06-01 -> 3.0, 2021-06-01 -> 4.0) -> `[nan, 3.0,
  3.0, 4.0, 4.0]`; a numeric-column fallback (`gdp_val` 5/6) -> `[nan, 5.0,
  5.0, 6.0, 6.0]`;
* the wrapper with a year-indexed Series -> `[nan, 1.5, 1.5, 2.5, 2.5]`, and
  `None` / empty -> all-NaN.

**Discriminating cases:** the as-of year (2019 stays NaN -- a forward-fill would
not), the `date`-column conversion and the numeric-column fallback.

NOT pinned here: `align_macro_to_daily`, `merge_macro_onto_target`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.features.macro_alignment import (
    _align_yearly_to_daily,
    align_yearly_series_to_daily,
)

_IDX = pd.DatetimeIndex(["2019-06-03", "2020-01-02", "2020-12-31", "2021-06-01", "2022-03-01"])
_DF = pd.DataFrame({"year": [2020, 2021], "value": [1.5, 2.5]})
_DATE_DF = pd.DataFrame({"date": ["2020-06-01", "2021-06-01"], "value": [3.0, 4.0]})
_NUMVAL_DF = pd.DataFrame({"year": [2020, 2021], "gdp_val": [5.0, 6.0]})
_NOYEAR_DF = pd.DataFrame({"x": [1, 2]})
_EMPTY_DF = pd.DataFrame()
_SERIES = pd.Series([1.5, 2.5], index=[2020, 2021], name="gdp")

_ALIGN_CASES = (
    (_DF, _IDX, "gdp"),
    (_EMPTY_DF, _IDX, "gdp"),
    (_NOYEAR_DF, _IDX, "gdp"),
    (_DATE_DF, _IDX, "gdp"),
    (_NUMVAL_DF, _IDX, "gdp"),
)

_ALIGN_CONTRACT = Contract(
    name="_align_yearly_to_daily",
    requires=None,
    ensures=lambda args, _kwargs, result: _align_matches(result, args[0]),
    cases=_ALIGN_CASES,
)

_WRAP_CASES = (
    (_SERIES, _IDX),
    (None, _IDX),
    (pd.Series(dtype=float), _IDX),
)

_WRAP_CONTRACT = Contract(
    name="align_yearly_series_to_daily",
    requires=None,
    ensures=lambda args, _kwargs, result: _wrap_matches(result, args[0]),
    cases=_WRAP_CASES,
)


def _vals_match(got, expected) -> bool:
    if len(got) != len(expected):
        return False
    for a, b in zip(got, expected, strict=False):
        if pd.isna(a) and pd.isna(b):
            continue
        if pd.isna(a) or pd.isna(b) or abs(float(a) - float(b)) > 1e-9:
            return False
    return True


def _align_matches(result, df) -> bool:
    if df is _DF:
        return _vals_match(result, [np.nan, 1.5, 1.5, 2.5, 2.5]) and result.name == "gdp"
    if df is _DATE_DF:
        return _vals_match(result, [np.nan, 3.0, 3.0, 4.0, 4.0])
    if df is _NUMVAL_DF:
        return _vals_match(result, [np.nan, 5.0, 5.0, 6.0, 6.0])
    return result.isna().all()


def _wrap_matches(result, yearly) -> bool:
    if yearly is _SERIES:
        return _vals_match(result, [np.nan, 1.5, 1.5, 2.5, 2.5])
    return result.isna().all()


def test_the_align_contract_holds():
    assert _ALIGN_CONTRACT.check(_align_yearly_to_daily) == len(_ALIGN_CASES)


def test_the_asof_alignment():
    r = _align_yearly_to_daily(_DF, _IDX, "gdp")
    assert _vals_match(r, [np.nan, 1.5, 1.5, 2.5, 2.5])
    assert r.name == "gdp"


def test_the_asof_year_attr():
    r = _align_yearly_to_daily(_DF, _IDX, "gdp")
    asof = r.attrs["asof_year"]
    assert pd.isna(asof.iloc[0])
    assert asof.iloc[1] == 2020.0 and asof.iloc[3] == 2021.0


def test_the_fallbacks():
    assert _align_yearly_to_daily(_EMPTY_DF, _IDX, "gdp").isna().all()
    assert _align_yearly_to_daily(_NOYEAR_DF, _IDX, "gdp").isna().all()
    assert _vals_match(_align_yearly_to_daily(_DATE_DF, _IDX, "gdp"), [np.nan, 3.0, 3.0, 4.0, 4.0])
    assert _vals_match(
        _align_yearly_to_daily(_NUMVAL_DF, _IDX, "gdp"), [np.nan, 5.0, 5.0, 6.0, 6.0]
    )


def test_the_wrapper_contract_holds():
    assert _WRAP_CONTRACT.check(align_yearly_series_to_daily) == len(_WRAP_CASES)


def test_the_wrapper_values():
    assert _vals_match(align_yearly_series_to_daily(_SERIES, _IDX), [np.nan, 1.5, 1.5, 2.5, 2.5])
    assert align_yearly_series_to_daily(None, _IDX).isna().all()
    assert align_yearly_series_to_daily(pd.Series(dtype=float), _IDX).isna().all()


def test_the_contract_refuses_the_no_asof_mutation():
    def forward_fill_all(yearly_df, daily_index, variable_name):
        """Bad: forward-fills from the first value so the 2019 day is filled."""
        r = _align_yearly_to_daily(yearly_df, daily_index, variable_name)
        if r.notna().any():
            r = r.bfill()
        return r

    got = forward_fill_all(_DF, _IDX, "gdp")
    assert not pd.isna(got.iloc[0])
    try:
        _ALIGN_CONTRACT.check(forward_fill_all)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the future-filled leading day.
        pass
    else:
        raise AssertionError("the clause accepted the future-filled leading day")


def test_the_contract_refuses_the_drop_date_column_mutation():
    def no_date_support(yearly_df, daily_index, variable_name):
        """Bad: ignores the `date` column (returns all NaN)."""
        if "date" in yearly_df.columns and "year" not in yearly_df.columns:
            return pd.Series(np.nan, index=daily_index, name=variable_name)
        return _align_yearly_to_daily(yearly_df, daily_index, variable_name)

    got = no_date_support(_DATE_DF, _IDX, "gdp")
    assert got.isna().all()
    try:
        _ALIGN_CONTRACT.check(no_date_support)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the dropped date-column support.
        pass
    else:
        raise AssertionError("the clause accepted the dropped date-column support")
