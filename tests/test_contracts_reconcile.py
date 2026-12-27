"""R279: forty-fifth contract -- `quality/data_reconciliation.reconcile_financial_data`.

The docstring names four steps and the return shape:

    "Run full reconciliation pipeline on financial statement DataFrames.
     Steps: 1. Normalize field names to canonical schema / 2. Validate filing dates
     (no time travel) / 3. Remove duplicate filings / 4. Detect stale data
     Returns: (income_df, balance_df, cashflow_df, reconciliation_report)"

Measured on the pipeline:

* the return is a **4-tuple** in that order;
* `report` has `statements_reconciled` (a count) and `issues` (a list);
* an EMPTY statement is **skipped** (`if df.empty: continue`) -- so a run with one
  populated statement reports `statements_reconciled == 1`, not 3;
* a stale statement adds an issue with `statement`, `issue: "stale_data"` and the
  staleness detail;
* the steps chain: `totalRevenue` comes back as `revenue` in the returned frame.

The discriminating case is the empty-statement skip: a body counting all three
statements would report 3 where the code reports 1.
"""

from __future__ import annotations

import datetime

import pandas as pd

from operator1.contracts import Contract, ContractViolation, checked
from operator1.quality.data_reconciliation import reconcile_financial_data

_TODAY = pd.Timestamp(datetime.date.today())
_OLD_FILING = (_TODAY - pd.Timedelta(days=400)).strftime("%Y-%m-%d")


def _income(old: bool = True) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "totalRevenue": [1.0],
            "report_date": pd.to_datetime(["2024-01-01"]),
            "filing_date": pd.to_datetime([_OLD_FILING if old else str(_TODAY.date())]),
        }
    )


def _ensures_reconcile(args, _kwargs, result) -> bool:
    if not isinstance(result, tuple) or len(result) != 4:
        return False
    income, balance, cashflow, report = result
    if not all(isinstance(df, pd.DataFrame) for df in (income, balance, cashflow)):
        return False
    if not isinstance(report, dict):
        return False
    if "statements_reconciled" not in report or "issues" not in report:
        return False
    if not isinstance(report["issues"], list):
        return False
    # empty statements are skipped: the count equals the populated ones
    populated = sum(1 for df in args if isinstance(df, pd.DataFrame) and not df.empty)
    if report["statements_reconciled"] != populated:
        return False
    # every issue names its statement and its issue kind
    return all({"statement", "issue"} <= set(i) for i in report["issues"])


RECONCILE_CONTRACT = Contract(
    name="reconcile_financial_data",
    requires=None,
    ensures=_ensures_reconcile,
    cases=(
        (_income(), pd.DataFrame(), pd.DataFrame()),
        (pd.DataFrame(), pd.DataFrame(), pd.DataFrame()),
        (_income(old=False), pd.DataFrame(), pd.DataFrame()),
    ),
)


def test_the_reconcile_contract_holds():
    assert RECONCILE_CONTRACT.check(reconcile_financial_data) == len(RECONCILE_CONTRACT.cases)


def test_the_return_is_a_four_tuple_in_order():
    inc, bal, cf, rep = reconcile_financial_data(_income(), pd.DataFrame(), pd.DataFrame())
    assert isinstance(inc, pd.DataFrame)
    assert isinstance(bal, pd.DataFrame)
    assert isinstance(cf, pd.DataFrame)
    assert isinstance(rep, dict)


def test_an_empty_statement_is_skipped_not_counted():
    """The discriminating case: one populated statement -> statements_reconciled == 1."""
    _inc, _bal, _cf, rep = reconcile_financial_data(_income(), pd.DataFrame(), pd.DataFrame())
    assert rep["statements_reconciled"] == 1, rep
    # all three empty -> 0
    _i, _b, _c, rep0 = reconcile_financial_data(pd.DataFrame(), pd.DataFrame(), pd.DataFrame())
    assert rep0["statements_reconciled"] == 0, rep0


def test_the_field_names_are_normalized_in_the_returned_frame():
    inc, _bal, _cf, _rep = reconcile_financial_data(_income(), pd.DataFrame(), pd.DataFrame())
    assert "revenue" in inc.columns, list(inc.columns)
    assert "totalRevenue" not in inc.columns


def test_a_stale_statement_adds_a_stale_data_issue():
    _i, _b, _c, rep = reconcile_financial_data(_income(old=True), pd.DataFrame(), pd.DataFrame())
    stale = [i for i in rep["issues"] if i["issue"] == "stale_data"]
    assert stale, rep["issues"]
    assert stale[0]["statement"] == "income"
    assert "days_since_latest" in stale[0]["detail"]


def test_a_fresh_statement_adds_no_stale_issue():
    _i, _b, _c, rep = reconcile_financial_data(_income(old=False), pd.DataFrame(), pd.DataFrame())
    assert not [i for i in rep["issues"] if i["issue"] == "stale_data"], rep["issues"]


def test_the_contract_refuses_two_broken_bodies():
    def counts_empty_statements(income, balance, cashflow):
        """Counts all three statements regardless of emptiness."""
        inc, bal, cf, rep = reconcile_financial_data(income, balance, cashflow)
        rep["statements_reconciled"] = 3
        return inc, bal, cf, rep

    def returns_a_three_tuple(income, balance, cashflow):
        """Drops the report: the documented shape is a 4-tuple."""
        inc, bal, cf, _rep = reconcile_financial_data(income, balance, cashflow)
        return inc, bal, cf

    for broken in (counts_empty_statements, returns_a_three_tuple):
        try:
            RECONCILE_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(reconcile_financial_data, RECONCILE_CONTRACT)
    _inc, _bal, _cf, rep = wrapped(_income(), pd.DataFrame(), pd.DataFrame())
    assert rep["statements_reconciled"] == 1
    assert getattr(wrapped, "__wrapped__", None) is reconcile_financial_data
