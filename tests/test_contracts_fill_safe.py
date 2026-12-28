"""R466: two-hundred-and-fifty-eighth contract -- `operator1.estimation.
fill_safe.ffill_bfill_within` and `leading_gap_columns`.

`ffill_bfill_within(series)`: forward-fill, then backward-fill **only at/after
the first real observation** -- rows before the first observation stay NaN
(`series.ffill().bfill()` would have backfilled them from the future). The
index and name are preserved; an entirely empty series returns unchanged.

`leading_gap_columns(frame)`: the columns whose first row is NaN **and** that
have at least one non-NaN value somewhere (those are the ones
`ffill().bfill()` would have backfilled from the future); an empty frame -> [].

Measured and pinned:

* `[nan, nan, 1.0, nan, nan, 4.0, nan]` -> **`[nan, nan, 1.0, 1.0, 1.0, 4.0,
  4.0]`** -- the leading two NaNs stay NaN, while `ffill().bfill()` yields `[1.0,
  1.0, 1.0, ...]`; name preserved;
* an all-NaN series -> all NaN; `[1.0, nan, 2.0]` -> `[1.0, 1.0, 2.0]`; an empty
  series -> [];
* `leading_gap_columns` on a 4-column frame (`a` leading NaN, `b` full, `c`
  all-NaN, `d` NaN then 5.0) -> **`["a", "d"]`** (c excluded: no value at all);
  an empty frame -> [].

**Discriminating cases:** the leading-NaN preservation (the difference from
`ffill().bfill()`), the all-NaN vs has-a-value split in the gap detector, and the
empty inputs.

NOT pinned here: `ffill_bfill_frame` (a thin apply wrapper).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.estimation.fill_safe import ffill_bfill_within, leading_gap_columns

_LEADING = pd.Series([np.nan, np.nan, 1.0, np.nan, np.nan, 4.0, np.nan], name="x")
_ALL_NAN = pd.Series([np.nan, np.nan])
_NO_GAP = pd.Series([1.0, np.nan, 2.0])
_EMPTY_S = pd.Series(dtype=float)
_DF = pd.DataFrame(
    {
        "a": [np.nan, 1.0, 2.0],
        "b": [1.0, 2.0, 3.0],
        "c": [np.nan, np.nan, np.nan],
        "d": [np.nan, np.nan, 5.0],
    }
)
_EMPTY_DF = pd.DataFrame()


def _fill_expected(s: pd.Series) -> list[float]:
    return {
        id(_LEADING): [float("nan"), float("nan"), 1.0, 1.0, 1.0, 4.0, 4.0],
        id(_ALL_NAN): [float("nan"), float("nan")],
        id(_NO_GAP): [1.0, 1.0, 2.0],
        id(_EMPTY_S): [],
    }[id(s)]


def _same(a: list, b: list) -> bool:
    if len(a) != len(b):
        return False
    for x, y in zip(a, b, strict=False):
        if pd.isna(x) and pd.isna(y):
            continue
        if pd.isna(x) or pd.isna(y) or float(x) != float(y):
            return False
    return True


_CASES = ((_LEADING,), (_ALL_NAN,), (_NO_GAP,), (_EMPTY_S,))

FILL_CONTRACT = Contract(
    name="ffill_bfill_within",
    requires=None,
    ensures=lambda args, _kwargs, result: _same(list(result), _fill_expected(args[0])),
    cases=_CASES,
)
GAP_CONTRACT = Contract(
    name="leading_gap_columns",
    requires=None,
    ensures=lambda args, _kwargs, result: result == (["a", "d"] if args[0] is _DF else []),
    cases=((_DF,), (_EMPTY_DF,)),
)


def test_the_fill_contract_holds():
    assert FILL_CONTRACT.check(ffill_bfill_within) == len(_CASES)


def test_the_leading_gap_stays_nan():
    got = ffill_bfill_within(_LEADING)
    assert pd.isna(got.iloc[0]) and pd.isna(got.iloc[1])
    assert got.iloc[2] == 1.0 and got.iloc[3] == 1.0 and got.iloc[4] == 1.0
    assert got.iloc[5] == 4.0 and got.iloc[6] == 4.0
    # the naive ffill().bfill() would have filled the leading NaNs
    assert _LEADING.ffill().bfill().iloc[0] == 1.0
    assert pd.isna(got.iloc[0])


def test_the_name_is_preserved():
    assert ffill_bfill_within(_LEADING).name == "x"


def test_the_all_nan_and_no_gap_series():
    assert ffill_bfill_within(_ALL_NAN).isna().all()
    assert ffill_bfill_within(_NO_GAP).tolist() == [1.0, 1.0, 2.0]
    assert list(ffill_bfill_within(_EMPTY_S)) == []


def test_the_gap_contract_holds():
    assert GAP_CONTRACT.check(leading_gap_columns) == 2


def test_the_gap_columns():
    assert leading_gap_columns(_DF) == ["a", "d"]
    assert leading_gap_columns(_EMPTY_DF) == []


def test_the_contract_refuses_the_naive_bfill_mutation():
    def naive(series: pd.Series) -> pd.Series:
        """Bad: plain ffill().bfill(), which backfills the leading NaNs."""
        return series.ffill().bfill()

    got = naive(_LEADING)
    assert got.iloc[0] == 1.0
    try:
        FILL_CONTRACT.check(naive)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the future-leaking bfill.
        pass
    else:
        raise AssertionError("the clause accepted the naive bfill")


def test_the_contract_refuses_the_all_nan_gap_mutation():
    def include_all_nan(frame: pd.DataFrame) -> list[str]:
        """Bad: reports a fully-NaN column as a leading gap."""
        if frame.empty:
            return []
        first_row = frame.iloc[0]
        return [col for col in frame.columns if pd.isna(first_row[col])]

    got = include_all_nan(_DF)
    assert got == ["a", "c", "d"]
    assert got != leading_gap_columns(_DF)
    try:
        GAP_CONTRACT.check(include_all_nan)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the all-NaN column as a gap.
        pass
    else:
        raise AssertionError("the clause accepted the all-NaN column as a gap")
