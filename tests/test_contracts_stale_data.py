"""R265: thirty-first contract -- `quality/data_reconciliation.detect_stale_data`.

The function's docstring: "Check if the most recent filing is stale (older than
threshold). Returns a dict with staleness info for logging/reporting."

Measured, it has **four** branches, and two of them report `stale=True` for opposite
reasons:

| input                     | result                                        |
|---------------------------|-----------------------------------------------|
| empty frame / no date col | `{'stale': False, 'reason': 'no_data'}`       |
| dates present but all NaT | `{'stale': True,  'reason': 'no_valid_dates'}`|
| latest > threshold days   | `{'stale': True,  'latest_filing': ..., ...}` |
| latest <= threshold days  | `{'stale': False, 'latest_filing': ..., ...}` |

So "no data at all" is NOT stale (there is nothing to be stale), while "a date column
that holds no valid date" IS stale (a filing exists but cannot be dated -- that is the
failure case). The clause pins the boundary (`days_old > threshold` is stale; equal is
not) and the two reason branches.
"""

from __future__ import annotations

import datetime

import pandas as pd

from operator1.contracts import Contract, ContractViolation, checked
from operator1.quality.data_reconciliation import detect_stale_data

_TODAY = pd.Timestamp(datetime.date.today())
_OLD = (_TODAY - pd.Timedelta(days=400)).strftime("%Y-%m-%d")
_NEW = (_TODAY - pd.Timedelta(days=10)).strftime("%Y-%m-%d")


def _frame(dates: list[str | None]) -> pd.DataFrame:
    return pd.DataFrame({"filing_date": dates})


def _ensures_stale(args, _kwargs, result) -> bool:
    if not isinstance(result, dict):
        return False
    if "stale" not in result or not isinstance(result["stale"], bool):
        return False
    df = args[0]
    threshold = args[1] if len(args) > 1 else _kwargs.get("stale_threshold_days", 180)
    # a reason is present exactly when there are no usable dates
    has_reason = "reason" in result
    if has_reason and result["reason"] not in ("no_data", "no_valid_dates"):
        return False
    if has_reason:
        return True
    # no reason: the frame had usable dates, so the verdict must match the ACTUAL age
    # of the latest date in the frame -- recomputed here, not taken from the result.
    # (Measured: a body reporting `days_since_latest: 0` passed when the clause trusted
    # the reported number.)
    col = "filing_date" if "filing_date" in df.columns else "report_date"
    if col not in df.columns or df.empty:
        return False  # this branch always has a reason
    latest = pd.to_datetime(df[col]).max()
    if pd.isna(latest):
        return False  # the no_valid_dates branch
    actual_days = (pd.Timestamp(datetime.date.today()) - latest).days
    if result.get("days_since_latest") != actual_days:
        return False
    return result["stale"] is (actual_days > threshold)


STALE_CONTRACT = Contract(
    name="detect_stale_data",
    requires=None,
    ensures=_ensures_stale,
    cases=(
        (_frame([_OLD]),),
        (_frame([_NEW]),),
        (_frame([]),),
        (pd.DataFrame({"v": [1.0]}),),
        (_frame([None]),),
    ),
)


def test_the_stale_contract_holds():
    assert STALE_CONTRACT.check(detect_stale_data) == len(STALE_CONTRACT.cases)


def test_an_old_filing_is_stale_with_the_days_count():
    got = detect_stale_data(_frame([_OLD]))
    assert got["stale"] is True
    assert got["days_since_latest"] > 180
    assert got["threshold_days"] == 180
    assert "latest_filing" in got


def test_a_recent_filing_is_not_stale():
    got = detect_stale_data(_frame([_NEW]))
    assert got["stale"] is False
    assert got["days_since_latest"] < 180


def test_the_boundary_is_strictly_greater_than_the_threshold():
    """`days_old > threshold`: exactly at the threshold is not stale."""
    exactly = (_TODAY - pd.Timedelta(days=180)).strftime("%Y-%m-%d")
    got = detect_stale_data(_frame([exactly]), 180)
    assert got["stale"] is False, got
    just_over = (_TODAY - pd.Timedelta(days=181)).strftime("%Y-%m-%d")
    assert detect_stale_data(_frame([just_over]), 180)["stale"] is True


def test_an_empty_frame_is_not_stale_with_reason_no_data():
    got = detect_stale_data(_frame([]))
    assert got == {"stale": False, "reason": "no_data"}


def test_a_missing_date_column_is_no_data():
    got = detect_stale_data(pd.DataFrame({"v": [1.0]}))
    assert got == {"stale": False, "reason": "no_data"}


def test_a_date_column_with_no_valid_date_is_stale_with_its_own_reason():
    """A filing exists but cannot be dated: that is the failure case, so it IS stale."""
    got = detect_stale_data(_frame([None]))
    assert got == {"stale": True, "reason": "no_valid_dates"}


def test_the_contract_refuses_two_broken_bodies():
    def calls_everything_fresh(df, stale_threshold_days=180):
        """The guard that says nothing: a 400-day-old filing reads as fresh."""
        return {"stale": False, "days_since_latest": 0, "threshold_days": stale_threshold_days}

    def calls_everything_stale(df, stale_threshold_days=180):
        """A 10-day-old filing reads as stale: the check is inverted."""
        return {"stale": True, "days_since_latest": 999, "threshold_days": stale_threshold_days}

    for broken in (calls_everything_fresh, calls_everything_stale):
        try:
            STALE_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(detect_stale_data, STALE_CONTRACT)
    assert wrapped(_frame([_OLD]))["stale"] is True
    assert getattr(wrapped, "__wrapped__", None) is detect_stale_data
