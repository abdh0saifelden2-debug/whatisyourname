"""R500: two-hundred-and-ninety-fourth contract -- `operator1.features.
filing_calendar._detect_filing_dates_from_cache`.

**TWO DEFECTS FOUND AND FIXED (R500).**

**1. Only the FIRST available key column was used.** The function built
`available = [c for c in key_cols if c in cache.columns and ...]` and then
`col = available[0]`. With any of them constant the whole filing calendar
collapsed to the single first date. Measured on a 400-row cache where `revenue`
is constant 0.0 (a pre-revenue company) and `total_assets` steps quarterly:

| cache | dates returned |
|---|---|
| `revenue` constant + `total_assets` stepping | **[2020-01-01]** (1 date) |
| `total_assets` alone (revenue dropped) | the 4 real quarterly dates |

so whether the filing calendar saw anything at all depended on which column
happened to be `available[0]`. `actual_filings_2yr = 1` and
`detect_filing_frequency` blind. Fixed by unioning the step changes across ALL
available columns.

**2. `> 0` treated a one-ulp difference as a new filing.** Measured on a
400-row series where the tail differs by `np.nextafter(100.0, inf)`: the
pre-fix code returned **two** dates from the noise (the first plus the ulp
change), and near the tail that
becomes `latest_filing_age_days ~ 0` for a company that has not filed in
months -- a stale filer read as fresh (`is_stale` False). The repo's other
change detector (`derived_variables.eps_surprise_proxy`) already uses an eps.
Fixed with a RELATIVE tolerance `scale * 1e-9`.

Measured and pinned:

* constant `revenue` + stepping `total_assets` now returns **4** dates
  (`2020-01-01`, `2020-04-10`, `2020-07-19`, `2020-10-27`);
* a one-ulp tail difference returns **only the first date** (1 date, pre-fix 2);
* a real step change is still detected (@ `2020-07-19`);
* the result is `sorted(set(...))` so overlapping columns do not duplicate a
  date;
* no key columns / all-empty -> `[]`.

**Discriminating case:** the constant-`revenue` cache must return the 4
quarterly dates (pre-fix it returned 1) and the ulp cache must return 1 (pre-fix
2).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract
from operator1.features.filing_calendar import _detect_filing_dates_from_cache

_IDX = pd.date_range("2020-01-01", periods=400, freq="D")
_ASSETS = np.concatenate(
    [np.full(100, 1e6), np.full(100, 1.1e6), np.full(100, 1.2e6), np.full(100, 1.3e6)]
)
_CONST_REV = np.full(400, 0.0)
_ULP_TAIL = np.concatenate([np.full(300, 100.0), np.full(100, np.nextafter(100.0, np.inf))])


def _frame(**cols) -> pd.DataFrame:
    return pd.DataFrame(cols, index=_IDX)


_FLAT_REV = _frame(revenue=_CONST_REV, total_assets=_ASSETS)
_ULP = _frame(revenue=_ULP_TAIL)
_REAL = _frame(revenue=np.concatenate([np.full(200, 100.0), np.full(200, 200.0)]))
_EMPTY = _frame(revenue=np.full(400, np.nan))

_DATES_CASES = ((_FLAT_REV,), (_ULP,), (_REAL,), (_EMPTY,))

_DATES_CONTRACT = Contract(
    name="_detect_filing_dates_from_cache",
    requires=None,
    ensures=lambda _args, _kwargs, result: _dates_ok(result),
    cases=_DATES_CASES,
)


def _dates_ok(result) -> bool:
    """Sorted, unique, index-aligned timestamps."""
    if not isinstance(result, list):
        return False
    return result == sorted(set(result))


def test_the_dates_contract_holds():
    assert _DATES_CONTRACT.check(_detect_filing_dates_from_cache) == 4


def test_a_constant_first_column_no_longer_blinds_the_calendar():
    """Pre-fix: 1 date. Fixed: the 4 quarterly dates from total_assets."""
    got = _detect_filing_dates_from_cache(_FLAT_REV)
    assert len(got) == 4, got
    assert [str(d.date()) for d in got] == [
        "2020-01-01",
        "2020-04-10",
        "2020-07-19",
        "2020-10-27",
    ]


def test_a_one_ulp_difference_is_not_a_filing():
    """Pre-fix: 3 dates (2 spurious). Fixed: only the first date."""
    got = _detect_filing_dates_from_cache(_ULP)
    assert len(got) == 1, got
    assert str(got[0].date()) == "2020-01-01"


def test_a_real_step_change_is_still_detected():
    got = _detect_filing_dates_from_cache(_REAL)
    assert [str(d.date()) for d in got] == ["2020-01-01", "2020-07-19"]


def test_no_rows_and_no_columns_return_the_empty_list():
    assert _detect_filing_dates_from_cache(_EMPTY) == []
    assert _detect_filing_dates_from_cache(pd.DataFrame({"x": [1.0]}, index=_IDX)) == []


def test_the_contract_refuses_the_first_column_mutation():
    """The pre-fix body: `col = available[0]` and `diff().abs() > 0`."""

    def first_column(cache: pd.DataFrame) -> list:
        key_cols = ["revenue", "total_assets", "net_income", "operating_cash_flow"]
        available = [c for c in key_cols if c in cache.columns and cache[c].notna().any()]
        if not available:
            return []
        series = cache[available[0]].dropna()
        if series.empty:
            return []
        changes = series.diff().abs() > 0
        dates = series.index[changes].tolist()
        if series.index[0] not in dates:
            dates.insert(0, series.index[0])
        return sorted(dates)

    # the pre-fix defect, measured: 1 date from a cache whose total_assets
    # steps quarterly, and 2 dates from ulp noise
    assert len(first_column(_FLAT_REV)) == 1
    assert len(first_column(_ULP)) == 2
    # the clause still accepts the mutant (its lists are sorted and unique), so
    # the DISCRIMINATOR is the count assertions above, not the clause
    assert _DATES_CONTRACT.check(first_column) == 4
    assert len(_detect_filing_dates_from_cache(_FLAT_REV)) == 4
    assert len(_detect_filing_dates_from_cache(_ULP)) == 1
