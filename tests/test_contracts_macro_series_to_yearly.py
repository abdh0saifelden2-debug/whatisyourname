"""R504: two-hundred-and-ninety-eighth contract -- `operator1.steps.macro_mapping.
_series_to_yearly_df`.

**TWO DEFECTS FOUND AND FIXED (R504).**

**1. An INTEGER-YEAR index collapsed to 1970.** The function did
`series.index = pd.to_datetime(series.index)`, and `pd.to_datetime([2020, 2021])`
reads the ints as NANOSECONDS since the epoch:

    DatetimeIndex(['1970-01-01 00:00:00.000002020', '1970-01-01 00:00:00.000002021'])

Both land in 1970, so two years of macro data became ONE row. Measured:
`_series_to_yearly_df(pd.Series([1.0, 2.0], index=[2020, 2021]))` returned
**`[{'year': 1970, 'value': 2.0}]`**. An int-year index is an EXPECTED macro
shape in this repo: `tests/test_contracts_macro_alignment.py:51` builds
`pd.Series([1.5, 2.5], index=[2020, 2021], name="gdp")` and
`clients/macro_wbgapi.py:109` converts with `pd.to_datetime(..., format="%Y")`.

**2. The function MUTATED THE CALLER'S SERIES.** `series.index = ...` rewrote
the index of the object it was handed. `fetch_macro_data` passes each raw series
straight through and `main.py:1446` reuses the same `macro_data` dict afterwards
(`_validate_api_data` reads `series.index[0].date()` at main.py:352). Measured:
the caller's index dtype changed from `object` to `datetime64[ns]` across the
call.

Fixed: copy before touching the index, and convert a year-like integer index as
YEARS (`pd.to_datetime(idx.astype(str), format="%Y")`).

Measured and pinned:

| input index | pre-fix | fixed |
|---|---|---|
| `[2020, 2021]` | **`[{'year': 1970, 'value': 2.0}]`** (2 years -> 1 row) | `[{2020, 1.0}, {2021, 2.0}]` |
| `["2020-01-01", "2021-01-01"]` | converts | converts, and the caller's index stays a string index |
| a `DatetimeIndex` | passthrough | passthrough (unchanged) |
| monthly series | annual last | annual last |
| empty / `None` | empty frame | empty frame |

**Discriminating case:** the int-year index must yield years 2020 and 2021
(pre-fix: a single 1970 row).

NOT pinned here: `fetch_macro_data`'s network providers and `save_macro_metadata`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.contracts import Contract, ContractViolation
from operator1.steps.macro_mapping import _series_to_yearly_df

_INT_YEAR = pd.Series([1.0, 2.0], index=[2020, 2021])
_STR_DATE = pd.Series([1.0, 2.0], index=["2020-01-01", "2021-01-01"])
_DT = pd.Series([1.5], index=pd.date_range("2020-01-01", periods=1, freq="YS"))
_MONTHLY = pd.Series(np.arange(24.0), index=pd.date_range("2020-01-01", periods=24, freq="MS"))
_EMPTY = pd.Series([], dtype=float)

_CASES = ((_INT_YEAR,), (_STR_DATE,), (_DT,), (_MONTHLY,), (_EMPTY,), (None,))

_CONTRACT = Contract(
    name="_series_to_yearly_df",
    requires=None,
    ensures=lambda _args, _kwargs, result: _ok(result),
    cases=_CASES,
)


def _ok(result) -> bool:
    """A y ≤ 2-column frame with integer years and float values."""
    if not isinstance(result, pd.DataFrame):
        return False
    if result.empty:
        return list(result.columns) == ["year", "value"]
    if list(result.columns) != ["year", "value"]:
        return False
    return all(1900 <= int(y) <= 2200 for y in result["year"])


def test_the_contract_holds():
    assert _CONTRACT.check(_series_to_yearly_df) == len(_CASES)


def test_an_integer_year_index_is_read_as_years():
    """The discriminator: pre-fix this was ONE 1970 row."""
    df = _series_to_yearly_df(pd.Series([1.0, 2.0], index=[2020, 2021]))
    assert df.to_dict("records") == [
        {"year": 2020, "value": 1.0},
        {"year": 2021, "value": 2.0},
    ]


def test_the_caller_series_index_is_not_mutated():
    s = pd.Series([1.0, 2.0], index=["2020-01-01", "2021-01-01"])
    before = list(s.index)
    _series_to_yearly_df(s)
    assert list(s.index) == before
    assert s.index.dtype == object

    si = pd.Series([1.0, 2.0], index=[2020, 2021])
    _series_to_yearly_df(si)
    assert list(si.index) == [2020, 2021]


def test_a_datetime_index_passes_through():
    df = _series_to_yearly_df(_DT)
    assert df.to_dict("records") == [{"year": 2020, "value": 1.5}]


def test_a_monthly_series_resamples_to_annual_last():
    df = _series_to_yearly_df(_MONTHLY)
    assert df["year"].tolist() == [2020, 2021]
    assert df["value"].tolist() == [11.0, 23.0]


def test_the_empty_shapes():
    assert _series_to_yearly_df(_EMPTY).empty
    assert _series_to_yearly_df(None).empty


def test_the_contract_refuses_the_epoch_nanosecond_mutation():
    """The pre-fix body: `series.index = pd.to_datetime(series.index)`."""

    def old(series):
        series.index = pd.to_datetime(series.index)
        yearly = series.resample("YE").last().dropna()
        return pd.DataFrame({"year": yearly.index.year, "value": yearly.values})

    s = pd.Series([1.0, 2.0], index=[2020, 2021])
    got = old(s)
    assert got["year"].tolist() == [1970], got  # the pre-fix collapse
    assert len(got) == 1
    with pytest.raises(ContractViolation):
        _CONTRACT.check(old)
    # the fixed function keeps both years
    assert _series_to_yearly_df(pd.Series([1.0, 2.0], index=[2020, 2021])).shape[0] == 2
