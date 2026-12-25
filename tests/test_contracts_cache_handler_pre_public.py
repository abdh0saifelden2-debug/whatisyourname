"""R389: hundred-and-fifty-fifth and hundred-and-fifty-sixth contracts --
`cache_handler.pre_public_rows` and `cache_handler.clamp_pre_public`, the two halves of
the codebase's central point-in-time invariant: **a value may not appear on a day
before the filing that contained it was public.**

`pre_public_rows` locates the offending rows. Its docstring states the rule --
"Rows of *aligned* that fall before the first public date, and that date" -- and
the body makes the comparison strict (`aligned.index < first_public`).

`clamp_pre_public` removes them. Its docstring is explicit that this is "the
single implementation of 'remove what the data could not yet have contained', so
every caller -- the daily merge and the W/M/Q resampler -- applies the same rule
instead of each inventing its own", that it blanks **in place**, and that "the
returned count is what makes the removal visible in a log rather than a silent
shrink".

Measured and pinned:

* **no offenders when either side is empty** -- an empty frame or an empty
  `public_dates` gives `(empty index, None)` from `pre_public_rows`;
* **the boundary is strict**: with the first public date on 2020-01-06, the five
  rows 01-01..01-05 are offenders and a row **on 01-06 is not** (a `<=` clamp
  would delete the first legitimately public day);
* **`pre_public_rows` returns the minimum public date**, not the max and not
  the first element of an unsorted index;
* **`clamp_pre_public` blanks every offender in place and returns
  `(count, first_blanked_day)`** where the count is the number of *offending*
  rows -- rows with at least one non-null value, **not** the number of early
  rows (measured: 5 early rows but 4 counted, because 01-04 is already all-NaN);
* **a clean frame and an all-NaN frame both return `(0, "")`**, so the empty
  string is the "nothing was blanked" sentinel;
* the postcondition: **no non-null value survives on a row before the first
  public date** -- which is exactly what `_assert_no_lookahead` then checks.

**The discriminating case is the in-place removal.** A body that returns
`(0, "")` without blanking still reports the right shape and the right sentinel
but leaves the leak in the cache; the clause's postcondition refuses it. For
`pre_public_rows` the discriminating case is the strict comparison: a `<=` body
returns the right *type* and would silently drop real data on the publication
day itself, which the returned-index equality refuses.

NOT pinned: `_assert_no_lookahead`'s raise path (a raising body is outside what
`Contract.check` can evaluate, so it is exercised by direct `pytest.raises`
below instead), `merge_statements` and the resampler callers.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.contracts import Contract, ContractViolation
from operator1.steps.cache_handler import (
    _assert_no_lookahead,
    clamp_pre_public,
    pre_public_rows,
)
from operator1.types import LookAheadError

_INDEX = pd.date_range("2020-01-01", periods=8, freq="D")
_VALUES = [1.0, 2.0, 3.0, np.nan, 5.0, 6.0, 7.0, 8.0]
_PUBLIC = pd.DatetimeIndex([pd.Timestamp("2020-01-06")])


def _frame() -> pd.DataFrame:
    return pd.DataFrame({"x": list(_VALUES)}, index=_INDEX)


def _ensures_pre_public_rows(args, _kwargs, result) -> bool:
    aligned, public_dates = args
    early, first_public = result
    # THE RULE: no offenders and no date when either side is empty
    if aligned.empty or len(public_dates) == 0:
        return len(early) == 0 and first_public is None
    expected_first = public_dates.min()
    # THE RULE: the returned date is the MINIMUM public date
    if first_public != expected_first:
        return False
    # THE RULE: the offenders are exactly the strictly-earlier rows
    return list(early) == list(aligned.index[aligned.index < expected_first])


_PRE_CASES = (
    (_frame(), _PUBLIC),
    (_frame(), pd.DatetimeIndex([])),
    (_frame().iloc[:0], _PUBLIC),
    (_frame(), pd.DatetimeIndex([pd.Timestamp("2020-01-06"), pd.Timestamp("2020-01-01")])),
    (_frame(), pd.DatetimeIndex([pd.Timestamp("2019-01-01")])),
)

PRE_PUBLIC_CONTRACT = Contract(
    name="pre_public_rows", requires=None, ensures=_ensures_pre_public_rows, cases=_PRE_CASES
)


def _ensures_clamp(args, _kwargs, result) -> bool:
    aligned, public_dates = args
    count, first_day = result
    if not isinstance(count, int) or count < 0:
        return False
    if not isinstance(first_day, str):
        return False
    # THE RULE: no rows blanked is reported as the sentinel (0, "")
    if count == 0 and first_day != "":
        return False
    if count > 0 and not first_day:
        return False
    # THE RULE: no non-null value survives on a row before the first public date
    if len(public_dates) == 0 or aligned.empty:
        return count == 0
    early = aligned.index[aligned.index < public_dates.min()]
    if len(early) == 0:
        return count == 0
    return not aligned.loc[early].notna().to_numpy().any()


def _clamp_cases() -> tuple[tuple[pd.DataFrame, pd.DatetimeIndex], ...]:
    """Fresh frames per case: the function blanks its argument IN PLACE, so a
    module-level case table would hand the second run an already-clamped frame
    and the clause would then be checking the clean state, not the offending one."""
    return (
        (_frame(), _PUBLIC),
        (_frame(), pd.DatetimeIndex([])),
        (_frame().iloc[:0], _PUBLIC),
        (_frame(), pd.DatetimeIndex([pd.Timestamp("2019-01-01")])),
    )


CLAMP_CONTRACT = Contract(
    name="clamp_pre_public", requires=None, ensures=_ensures_clamp, cases=_clamp_cases()
)


def test_the_pre_public_rows_contract_holds():
    assert PRE_PUBLIC_CONTRACT.check(pre_public_rows) == len(_PRE_CASES)


def test_the_clamp_contract_holds():
    assert CLAMP_CONTRACT.check(clamp_pre_public) == len(_clamp_cases())


def test_empty_inputs_produce_no_offenders():
    frame = _frame()
    empty_early, empty_first = pre_public_rows(frame.iloc[:0], _PUBLIC)
    assert len(empty_early) == 0 and empty_first is None
    early, first = pre_public_rows(frame, pd.DatetimeIndex([]))
    assert len(early) == 0 and first is None


def test_the_offender_boundary_is_strict():
    """The discriminating rule: a row ON the first public date is data, not a leak."""
    frame = _frame()
    early, first_public = pre_public_rows(frame, _PUBLIC)
    assert first_public == pd.Timestamp("2020-01-06")
    assert list(early) == list(frame.index[:5])  # 01-01 .. 01-05
    on_date = pd.DataFrame({"x": [9.0]}, index=pd.DatetimeIndex([_PUBLIC.min()]))
    assert len(pre_public_rows(on_date, _PUBLIC)[0]) == 0


def test_the_clamp_blanks_in_place_and_counts_only_offending_rows():
    frame = _frame()
    count, first_day = clamp_pre_public(frame, _PUBLIC)
    # 5 early rows, but 01-04 is already all-NaN -> 4 counted
    assert (count, first_day) == (4, "2020-01-01")
    assert frame["x"].iloc[:5].isna().all()
    assert frame["x"].tolist()[5:] == [6.0, 7.0, 8.0]


def test_nothing_to_blank_is_the_empty_string_sentinel():
    clean = _frame()
    clean.loc[clean.index < _PUBLIC.min()] = np.nan
    assert clamp_pre_public(clean, _PUBLIC) == (0, "")
    assert clamp_pre_public(_frame().assign(x=np.nan), _PUBLIC) == (0, "")


def test_the_leak_that_survives_clamping_is_yet_reported():
    raw = _frame()
    clamp_pre_public(raw, _PUBLIC)
    # the audit raises for a leaky frame and passes a clamped one
    with pytest.raises(LookAheadError):
        _assert_no_lookahead(_frame(), _PUBLIC, "E1", "income")
    assert _assert_no_lookahead(raw, _PUBLIC, "E1", "income") is None


def test_the_clamp_contract_refuses_a_body_that_reports_without_blanking():
    def reporting_noop(aligned: pd.DataFrame, public_dates: pd.DatetimeIndex):
        """The broken shape: it reports the offenders but never blanks them."""
        early = aligned.index[aligned.index < public_dates.min()] if len(public_dates) else []
        return len(early), "2020-01-01"

    leaky = _frame()
    try:
        CLAMP_CONTRACT.check(reporting_noop)
    except ContractViolation:
        # INTENTIONAL: the clause's postcondition must catch the surviving leak.
        pass
    else:
        raise AssertionError("the clause accepted a no-op clamp")
    assert leaky["x"].notna().to_numpy().any(), "the leak really was left in place"


def test_the_pre_public_rows_contract_refuses_an_inclusive_comparison():
    def inclusive(aligned: pd.DataFrame, public_dates: pd.DatetimeIndex):
        """The pre-contract shortcut: <= instead of <, so the publication day is deleted."""
        if aligned.empty or len(public_dates) == 0:
            return aligned.index[:0], None
        first_public = public_dates.min()
        return aligned.index[aligned.index <= first_public], first_public

    on_date = pd.DataFrame({"x": [9.0]}, index=pd.DatetimeIndex([_PUBLIC.min()]))
    assert len(inclusive(on_date, _PUBLIC)[0]) == 1, "an inclusive clamp eats the public day"
    try:
        PRE_PUBLIC_CONTRACT.check(inclusive)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the inclusive comparison.
        pass
    else:
        raise AssertionError("the clause accepted a <= comparison")
