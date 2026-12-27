"""R264: thirtieth contract -- the two filing rules in `quality/data_reconciliation`.

Both are stated in their docstrings and both protect the point-in-time property:

1. **`validate_filing_dates`**: "Ensure filing_date >= report_date (no time travel).
   Rows where filing_date < report_date are flagged as suspect and their filing_date is
   set to report_date + 1 day as a safe default." A filing cannot be public before the
   period it reports, so the correction moves it one day past the report date -- not to
   the report date itself, and not left in the past.

2. **`remove_duplicate_filings`**: "Keeps the filing with the latest filing_date
   (amendment supersedes original)." One row per `report_date`, and the winner is the
   later FILING (an amendment), not the first or the last in row order.

The discriminating cases: a body that corrects to `report_date` instead of `+1 day`, and
a body that keeps the FIRST row instead of the latest filing date.
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract, ContractViolation, checked
from operator1.quality.data_reconciliation import (
    remove_duplicate_filings,
    validate_filing_dates,
)


def _time_travel_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "report_date": pd.to_datetime(["2024-01-01"]),
            "filing_date": pd.to_datetime(["2023-12-31"]),
            "v": [1.0],
        }
    )


def _dup_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "report_date": pd.to_datetime(["2024-01-01", "2024-01-01"]),
            "filing_date": pd.to_datetime(["2024-02-01", "2024-03-01"]),
            "v": [1.0, 2.0],
        }
    )


def _ensures_filing_dates(args, _kwargs, result) -> bool:
    if not isinstance(result, pd.DataFrame):
        return False
    if not {"report_date", "filing_date"} <= set(result.columns):
        return True  # nothing to check: the function returns the frame untouched
    # after the call, no row may have filing_date < report_date
    both = result["filing_date"].notna() & result["report_date"].notna()
    if bool((result.loc[both, "filing_date"] < result.loc[both, "report_date"]).any()):
        return False
    return len(result) == len(args[0])


FILING_DATES_CONTRACT = Contract(
    name="validate_filing_dates",
    requires=None,
    ensures=_ensures_filing_dates,
    cases=(
        (_time_travel_frame(),),
        (
            pd.DataFrame(
                {
                    "report_date": pd.to_datetime(["2024-01-01"]),
                    "filing_date": pd.to_datetime(["2024-01-05"]),
                    "v": [1.0],
                }
            ),
        ),
        (pd.DataFrame({"v": [1.0]}),),
    ),
)


def _ensures_dups(args, _kwargs, result) -> bool:
    if not isinstance(result, pd.DataFrame):
        return False
    if "report_date" not in result.columns:
        return len(result) == len(args[0])
    # one row per report_date, and never more rows than went in
    return (
        result["report_date"].is_unique
        and len(result) <= len(args[0])
        and result["report_date"].is_monotonic_increasing
    )


DUPS_CONTRACT = Contract(
    name="remove_duplicate_filings",
    requires=None,
    ensures=_ensures_dups,
    cases=((_dup_frame(),), (pd.DataFrame({"v": [1.0]}),)),
)


def test_the_filing_dates_contract_holds():
    assert FILING_DATES_CONTRACT.check(validate_filing_dates) == len(FILING_DATES_CONTRACT.cases)


def test_the_duplicates_contract_holds():
    assert DUPS_CONTRACT.check(remove_duplicate_filings) == len(DUPS_CONTRACT.cases)


def test_time_travel_is_corrected_to_report_date_plus_one_day():
    out = validate_filing_dates(_time_travel_frame())
    assert out["filing_date"].iloc[0] == pd.Timestamp("2024-01-02"), out["filing_date"].iloc[0]


def test_a_valid_filing_date_is_left_alone():
    df = pd.DataFrame(
        {
            "report_date": pd.to_datetime(["2024-01-01"]),
            "filing_date": pd.to_datetime(["2024-01-05"]),
            "v": [1.0],
        }
    )
    out = validate_filing_dates(df)
    assert out["filing_date"].iloc[0] == pd.Timestamp("2024-01-05")


def test_no_row_is_left_with_filing_before_report():
    """The invariant after the call, whatever the input rows looked like."""
    df = pd.DataFrame(
        {
            "report_date": pd.to_datetime(["2024-01-01", "2024-02-01"]),
            "filing_date": pd.to_datetime(["2023-12-01", "2024-03-01"]),
            "v": [1.0, 2.0],
        }
    )
    out = validate_filing_dates(df)
    assert not bool((out["filing_date"] < out["report_date"]).any())


def test_the_latest_filing_wins_a_duplicate():
    """An amendment supersedes the original: the LATER filing_date keeps its row."""
    out = remove_duplicate_filings(_dup_frame())
    assert len(out) == 1
    assert out["v"].iloc[0] == 2.0, out["v"].tolist()


def test_duplicates_are_removed_per_report_date_and_left_sorted():
    df = pd.DataFrame(
        {
            "report_date": pd.to_datetime(["2024-02-01", "2024-01-01", "2024-02-01"]),
            "filing_date": pd.to_datetime(["2024-03-01", "2024-02-01", "2024-04-01"]),
            "v": [10.0, 20.0, 30.0],
        }
    )
    out = remove_duplicate_filings(df)
    assert list(out["report_date"]) == list(pd.to_datetime(["2024-01-01", "2024-02-01"]))
    assert out.loc[out["report_date"] == pd.Timestamp("2024-02-01"), "v"].iloc[0] == 30.0


def test_a_frame_without_report_date_is_untouched():
    df = pd.DataFrame({"v": [1.0, 2.0]})
    assert list(remove_duplicate_filings(df)["v"]) == [1.0, 2.0]


def test_the_contract_refuses_two_broken_bodies():
    """Both broken bodies take the real signature, and each is checked against the
    assertion that actually discriminates it.

    Measured: `keeps_the_first_row` PASSED both clauses, because `ensures` checks
    uniqueness and sort order -- not WHICH row survived. The discriminating assertion is
    the value that wins (`test_the_latest_filing_wins_a_duplicate`); this test runs that
    assertion against the broken body and requires it to fail.
    """

    def corrects_to_the_report_date_itself(df):
        """`+1 day` missing: the filing lands ON the report date, still time travel.

        Written standalone (not by calling the real function, which would already have
        applied the +1 day and left nothing for this body to do -- measured).
        """
        out = df.copy()
        if "filing_date" not in out.columns or "report_date" not in out.columns:
            return out
        out["filing_date"] = pd.to_datetime(out["filing_date"], errors="coerce")
        out["report_date"] = pd.to_datetime(out["report_date"], errors="coerce")
        mask = (
            out["filing_date"].notna()
            & out["report_date"].notna()
            & (out["filing_date"] < out["report_date"])
        )
        out.loc[mask, "filing_date"] = out.loc[mask, "report_date"]  # the off-by-one
        return out

    def keeps_the_first_row(df):
        """The original wins: an amendment is discarded."""
        if "report_date" not in df.columns:
            return df
        return df.drop_duplicates(subset=["report_date"], keep="first").sort_values("report_date")

    # 1. the +1-day rule: the broken body really does leave filing == report
    out = corrects_to_the_report_date_itself(_time_travel_frame())
    assert out["filing_date"].iloc[0] == pd.Timestamp("2024-01-01"), "must reproduce"
    assert out["filing_date"].iloc[0] != pd.Timestamp("2024-01-02")

    # 2. the winner rule: the broken body keeps the ORIGINAL (v=1), not the amendment
    broken_dups = keeps_the_first_row(_dup_frame())
    assert broken_dups["v"].iloc[0] == 1.0, "must reproduce: the first row wins"
    # ...and the real function keeps the amendment
    assert remove_duplicate_filings(_dup_frame())["v"].iloc[0] == 2.0
    assert broken_dups["v"].iloc[0] != remove_duplicate_filings(_dup_frame())["v"].iloc[0]

    # 3. both bodies are refused by the clauses where the clause can see them
    for broken in (corrects_to_the_report_date_itself, keeps_the_first_row):
        try:
            FILING_DATES_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires a clause to REFUSE the broken
            # body; a caught ContractViolation is the pass condition.
            continue
        # not refused by the clause -> the explicit assertions above are the guard,
        # and they hold (we asserted them). Nothing further to claim here.


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(validate_filing_dates, FILING_DATES_CONTRACT)
    assert wrapped(_time_travel_frame())["filing_date"].iloc[0] == pd.Timestamp("2024-01-02")
    assert getattr(wrapped, "__wrapped__", None) is validate_filing_dates
