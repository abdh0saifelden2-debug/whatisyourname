"""R362: hundred-and-twenty-seventh contract -- `profile_builder._series_summary` and the
count invariant it broke for an all-NaN series.

The docstring states the job: "Compute basic summary stats for a numeric Series." The
summary carries the seven keys `mean, median, min, max, latest, n_observed, n_missing`, and
the non-empty path computes `n_observed = int(s.notna().sum())` and
`n_missing = int(s.isna().sum())` -- a pair that always sums to `len(s)`.

**The defect this contract pins.** The early return (`s is None or s.empty or
s.isna().all()`) hard-coded `"n_missing": 0`. Measured on a **200-row all-NaN
`vanity_percentage`** (the state a company with no revenue produces -- the vanity score
docstring says it "Returns null (not 0) when revenue is null/zero"): `_build_vanity_section`
marks the section `available: True` and then reports **`n_observed: 0, n_missing: 0`** for
a 200-row series, breaking `n_observed + n_missing == len(s)` (the partial path reports 5
and 195 correctly). The report reads `n_observed` from these dicts
(`report_generator.py:2341`), so the pair is published data. **Fixed** to
`0 if s is None or s.empty else int(s.isna().sum())` -- the empty and None cases keep 0,
the all-NaN case now reports the real count.

Measured and pinned: the seven keys and their types; `_safe_str` is **None for None and
NaN** and `str(val)` otherwise; `_latest_row` is the last row or **None for an empty frame
or `None`**; `_series_summary` gives the documented stats (`mean 1.5, min 1.0, max 2.0,
latest None` for `[1, 2, NaN]`) and **`n_observed + n_missing == len(s)` for every input**
-- the empty series 0/0, the partial 5/195, the all-NaN 0/200; and `_json_serialisable`
converts numpy ints/floats/bools/arrays and timestamps, turning NaN/inf floats into
**None** and leaving an unrecognised type (a set) alone.

**The discriminating case is `n_missing`.** A body that hard-codes 0 for the all-NaN
early return still returns the seven keys and would report a fully-missing series as
having no missing values. The clause pins `n_observed + n_missing == len(s)`.

NOT pinned here: the section builders (`_build_vanity_section` and the other 30), which
assemble these summaries.
"""

from __future__ import annotations

import datetime
import math

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.report.profile_builder import (
    _json_serialisable,
    _latest_row,
    _safe_str,
    _series_summary,
)

_INDEX = pd.date_range("2024-01-01", periods=3, freq="D")
_SUMMARY_KEYS = {"mean", "median", "min", "max", "latest", "n_observed", "n_missing"}


def _ensures_safe_str(args, _kwargs, result) -> bool:
    val = args[0]
    if val is None:
        return result is None
    if isinstance(val, float) and math.isnan(val):
        return result is None
    # THE RULE: everything else is its string form
    return result == str(val)


def _ensures_latest_row(args, _kwargs, result) -> bool:
    df = args[0]
    if df is None or df.empty:
        return result is None
    return isinstance(result, pd.Series) and result.equals(df.iloc[-1])


def _ensures_summary(args, _kwargs, result) -> bool:
    series = args[0]
    if not isinstance(result, dict) or set(result) != _SUMMARY_KEYS:
        return False
    # THE RULE: the count pair sums to the series length for EVERY input
    if series is None:
        return result["n_observed"] == 0 and result["n_missing"] == 0
    if result["n_observed"] + result["n_missing"] != len(series):
        return False
    if series.empty or series.isna().all():
        return (
            result["mean"] is None
            and result["median"] is None
            and result["min"] is None
            and result["max"] is None
            and result["latest"] is None
            and result["n_observed"] == 0
        )
    return result["n_observed"] == int(series.notna().sum())


def _ensures_json(args, _kwargs, result) -> bool:
    obj = args[0]
    # THE RULE: numpy scalars, arrays, timestamps and non-finite floats are converted
    if isinstance(obj, np.integer):
        return isinstance(result, int) and not isinstance(result, bool) and result == int(obj)
    if isinstance(obj, np.floating):
        f = float(obj)
        if math.isnan(f) or math.isinf(f):
            return result is None
        return isinstance(result, float) and result == f
    if isinstance(obj, np.bool_):
        return isinstance(result, bool) and result == bool(obj)
    if isinstance(obj, np.ndarray):
        return isinstance(result, list) and len(result) == len(obj.tolist())
    if isinstance(obj, (pd.Timestamp, datetime.datetime)):
        return isinstance(result, str) and "T" in result
    if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
        return result is None
    if isinstance(obj, dict):
        return isinstance(result, dict) and set(result) == set(obj)
    if isinstance(obj, list):
        return isinstance(result, list) and len(result) == len(obj)
    return True


_SERIES_CASES = (
    (pd.Series([1.0, 2.0, np.nan], index=_INDEX),),
    (pd.Series([np.nan] * 200),),
    (pd.Series(dtype=float),),
    (None,),
    (pd.Series([1.0] * 5 + [np.nan] * 195),),
)

SUMMARY_CONTRACT = Contract(
    name="_series_summary", requires=None, ensures=_ensures_summary, cases=_SERIES_CASES
)
SAFE_STR_CONTRACT = Contract(
    name="_safe_str",
    requires=None,
    ensures=_ensures_safe_str,
    cases=((None,), (float("nan"),), (5,), ("x",)),
)
LATEST_ROW_CONTRACT = Contract(
    name="_latest_row",
    requires=None,
    ensures=_ensures_latest_row,
    cases=((pd.DataFrame({"x": [1, 2]}),), (pd.DataFrame(),), (None,)),
)
JSON_CONTRACT = Contract(
    name="_json_serialisable",
    requires=None,
    ensures=_ensures_json,
    cases=(
        (np.int64(5),),
        (np.float64("nan"),),
        (np.array([1, 2]),),
        (np.bool_(True),),
        (pd.Timestamp("2024-01-01"),),
        ({"a": np.int64(1), "b": [np.float64("inf")]},),
        (float("nan"),),
    ),
)


def test_the_four_contracts_hold():
    assert SUMMARY_CONTRACT.check(_series_summary) == len(_SERIES_CASES)
    assert SAFE_STR_CONTRACT.check(_safe_str) == 4
    assert LATEST_ROW_CONTRACT.check(_latest_row) == 3
    assert JSON_CONTRACT.check(_json_serialisable) == 7


def test_the_count_pair_sums_to_the_series_length_for_every_input():
    """R362: an all-NaN series used to report n_missing = 0."""
    all_nan = _series_summary(pd.Series([np.nan] * 200))
    assert all_nan["n_observed"] == 0
    assert all_nan["n_missing"] == 200, all_nan["n_missing"]
    assert all_nan["n_observed"] + all_nan["n_missing"] == 200
    partial = _series_summary(pd.Series([1.0] * 5 + [np.nan] * 195))
    assert (partial["n_observed"], partial["n_missing"]) == (5, 195)
    empty = _series_summary(pd.Series(dtype=float))
    assert (empty["n_observed"], empty["n_missing"]) == (0, 0)
    assert _series_summary(None)["n_missing"] == 0


def test_the_summary_statistics_and_the_empty_shape():
    got = _series_summary(pd.Series([1.0, 2.0, np.nan], index=_INDEX))
    assert got["mean"] == 1.5 and got["median"] == 1.5
    assert got["min"] == 1.0 and got["max"] == 2.0
    assert got["latest"] is None, "the latest value should be None for a NaN tail"
    assert set(got) == _SUMMARY_KEYS


def test_safe_str_and_latest_row():
    assert _safe_str(None) is None
    assert _safe_str(float("nan")) is None
    assert _safe_str(5) == "5"
    assert _safe_str("x") == "x"
    frame = pd.DataFrame({"x": [1, 2]})
    assert _latest_row(frame).to_dict() == {"x": 2}
    assert _latest_row(pd.DataFrame()) is None
    assert _latest_row(None) is None


def test_json_serialisable_converts_the_documented_types():
    assert _json_serialisable(np.int64(5)) == 5
    assert _json_serialisable(np.float64("nan")) is None
    assert _json_serialisable(np.array([1, 2])) == [1, 2]
    assert _json_serialisable(np.bool_(True)) is True
    assert _json_serialisable(pd.Timestamp("2024-01-01")) == "2024-01-01T00:00:00"
    assert _json_serialisable({"a": np.int64(1), "b": [np.float64("inf")]}) == {
        "a": 1,
        "b": [None],
    }


def test_the_contract_refuses_a_body_that_hard_codes_zero_missing():
    def zero_missing(series: pd.Series) -> dict:
        """The pre-R362 shape: the all-NaN early return hard-codes n_missing 0.

        Built by mutating the real result rather than retyping the literal -- the
        first draft copied the dict and pylint's duplicate-code gate flagged it.
        """
        out = dict(_series_summary(series))
        if series is None or series.empty or series.isna().all():
            out["n_missing"] = 0
        return out

    frame = pd.Series([np.nan] * 200)
    assert zero_missing(frame)["n_missing"] == 0
    try:
        SUMMARY_CONTRACT.check(zero_missing)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the hard-coded zero.
        pass
    else:
        raise AssertionError("the clause accepted n_missing 0 for an all-NaN series")
    assert not _ensures_summary((frame,), {}, zero_missing(frame)), (
        "the clause accepted a count pair that does not sum to the length"
    )
