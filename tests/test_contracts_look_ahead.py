"""R262: twenty-eighth contract -- `quality/data_quality.check_look_ahead`.

This is the point-in-time guard, and its docstring is the rule:

    "Scan for look-ahead violations in a daily feature table.
     Looks for any ``_report_date`` columns left from as-of merges and verifies that
     ``report_date <= index date`` for every row."

So a violation is a row where a `*report_date*` column holds a date **strictly after**
that row's index date -- a filing that was not yet public on the day the row describes.
The clause pins:

* a row with `report_date > index date` is reported, with entity, column, day and the
  report date;
* a row with `report_date == index date` is NOT a violation (`<=` is the rule);
* a frame with no report_date column is clean;
* a clean frame returns an empty list.

The discriminating half is the boundary: a body using `<` instead of `<=` would flag
every same-day filing, and one using `>=` would miss the real violation.
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract, ContractViolation, checked
from operator1.quality.data_quality import check_look_ahead


def _frame(report_dates: list[str]) -> pd.DataFrame:
    idx = pd.to_datetime(["2024-01-02", "2024-01-03"])
    return pd.DataFrame(
        {"x": [1.0, 2.0], "x_report_date": pd.to_datetime(report_dates)},
        index=idx,
    )


def _ensures_look_ahead(args, _kwargs, result) -> bool:
    df = args[0]
    if not isinstance(result, list):
        return False
    if not all(isinstance(v, dict) for v in result):
        return False
    # every violation names the entity, the column, the day and the report date
    for v in result:
        if not {"entity", "column", "day", "report_date"} <= set(v):
            return False
    # and every reported violation is real: the report date is strictly after the day
    for v in result:
        if pd.Timestamp(v["report_date"]) <= pd.Timestamp(v["day"]):
            return False
    # ...and the count matches the rows that actually violate the rule
    idx = pd.to_datetime(df.index)
    expected = 0
    for col in [c for c in df.columns if "report_date" in c.lower()]:
        series = pd.to_datetime(df[col], errors="coerce")
        expected += int((series.notna() & (series > idx)).sum())
    return len(result) == expected


LOOKAHEAD_CONTRACT = Contract(
    name="check_look_ahead",
    requires=None,
    ensures=_ensures_look_ahead,
    cases=(
        (_frame(["2024-01-02", "2024-01-05"]),),
        (_frame(["2024-01-02", "2024-01-03"]),),
        (pd.DataFrame({"x": [1.0, 2.0]}, index=pd.to_datetime(["2024-01-02", "2024-01-03"])),),
    ),
)


def test_the_look_ahead_contract_holds():
    assert LOOKAHEAD_CONTRACT.check(check_look_ahead) == len(LOOKAHEAD_CONTRACT.cases)


def test_a_future_report_date_is_a_violation():
    got = check_look_ahead(_frame(["2024-01-02", "2024-01-05"]))
    assert len(got) == 1, got
    assert got[0]["column"] == "x_report_date"
    assert got[0]["day"] == "2024-01-03"
    assert got[0]["report_date"] == "2024-01-05"
    assert got[0]["entity"] == "target"


def test_a_same_day_report_date_is_not_a_violation():
    """The `<=` boundary: a filing published on the day itself is in time."""
    assert check_look_ahead(_frame(["2024-01-02", "2024-01-03"])) == []


def test_a_frame_with_no_report_date_column_is_clean():
    df = pd.DataFrame({"x": [1.0, 2.0]}, index=pd.to_datetime(["2024-01-02", "2024-01-03"]))
    assert check_look_ahead(df) == []


def test_the_entity_id_is_carried_into_every_violation():
    got = check_look_ahead(_frame(["2024-01-02", "2024-01-05"]), entity_id="ACME")
    assert all(v["entity"] == "ACME" for v in got)


def test_the_contract_refuses_two_broken_bodies():
    def uses_strict_less(df, entity_id="target"):
        """The off-by-one direction: `<` instead of `<=` flags a filing published BEFORE
        the day it describes (an early report, which is not a look-ahead at all)."""
        idx = pd.to_datetime(df.index)
        out = []
        for col in [c for c in df.columns if "report_date" in c.lower()]:
            series = pd.to_datetime(df[col], errors="coerce")
            out.extend(
                {"entity": entity_id, "column": col, "day": str(ts.date())}
                for ts in df.index[series.notna() & (series < idx)]
            )
        return out

    def never_reports(df, entity_id="target"):
        """The R192-R203 shape: the guard runs and says nothing."""
        return []

    for broken in (never_reports,):
        try:
            LOOKAHEAD_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")

    # The strict-`<` body needs a frame where a report date is BEFORE its index date:
    # that is an early filing (not a look-ahead), and the body wrongly flags it.
    early = _frame(["2024-01-02", "2024-01-01"])
    assert check_look_ahead(early) == [], "an early filing is not a look-ahead"
    assert len(uses_strict_less(early)) == 1, "the broken body must flag the early filing"
    assert LOOKAHEAD_CONTRACT.ensures((early,), {}, uses_strict_less(early)) is False


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(check_look_ahead, LOOKAHEAD_CONTRACT)
    assert len(wrapped(_frame(["2024-01-02", "2024-01-05"]))) == 1
    assert getattr(wrapped, "__wrapped__", None) is check_look_ahead
