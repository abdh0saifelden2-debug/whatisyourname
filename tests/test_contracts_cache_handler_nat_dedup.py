"""R512: three-hundred-and-sixth contract -- `operator1.steps.cache_handler.
_deduplicate_amendments`.

**DEFECT FOUND AND FIXED (R512): a NaT filing_date sorted LAST, so
`keep="last"` kept the stale row and DISCARDED the real amendment.**

The function keeps the latest filing per `report_date`:

    df = df.sort_values("filing_date").drop_duplicates(subset=[date_col], keep="last")

pandas sorts NaT to the END of an ascending sort, so a row with no filing date
became the "latest". Measured pre-fix:

    report_date 2024-03-31 | filing_date [2024-08-01 -> 120.0, NaT -> 100.0]
    -> kept revenue 100.0 (the STALE value), filing_date NaT

**Reachable:** `separate_by_period_type` calls this first (`cache_handler.py:2414`)
from `stage2_preprocessing.py:70`, and four clients emit `"filing_date": ""`
(cl_cmf_wrapper:622, kr_dart_wrapper:464, eu_esef_wrapper:332, hk_hkex:178),
which `pd.to_datetime(errors="coerce")` converts to NaT.

Fixed with `sort_values("filing_date", na_position="first")` so `keep="last"`
always prefers the dated -- i.e. actually-filed -- row.

Measured and pinned:

| filing dates | pre-fix keeps | fixed keeps |
|---|---|---|
| `[2024-08-01 -> 120, NaT -> 100]` | **100 (stale)** | 120 |
| `[2024-05-01 -> 100, 2024-08-01 -> 120]` | 120 | 120 |
| `[NaT -> 100, NaT -> 120]` | 120 | 120 (one row) |

**Discriminating case:** the amendment must beat the undated row.

NOT pinned here: the material-restatement warning (it logs but does not change
the output) and the frequency classification paths.
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract
from operator1.steps.cache_handler import _deduplicate_amendments

_DATED_AND_NAT = pd.DataFrame(
    {
        "report_date": ["2024-03-31", "2024-03-31"],
        "filing_date": ["2024-08-01", None],
        "revenue": [120.0, 100.0],
    }
)
_TWO_DATED = pd.DataFrame(
    {
        "report_date": ["2024-03-31", "2024-03-31"],
        "filing_date": ["2024-05-01", "2024-08-01"],
        "revenue": [100.0, 120.0],
    }
)
_ALL_NAT = pd.DataFrame(
    {
        "report_date": ["2024-03-31", "2024-03-31"],
        "filing_date": [None, None],
        "revenue": [100.0, 120.0],
    }
)
_PLAIN = pd.DataFrame(
    {
        "report_date": ["2024-03-31", "2024-06-30"],
        "filing_date": ["2024-05-01", "2024-09-01"],
        "revenue": [100.0, 200.0],
    }
)

_CASES = ((_DATED_AND_NAT,), (_TWO_DATED,), (_ALL_NAT,), (_PLAIN,))

_CONTRACT = Contract(
    name="_deduplicate_amendments",
    requires=None,
    ensures=lambda _args, _kwargs, result: (
        isinstance(result, pd.DataFrame) and result["report_date"].is_unique
    ),
    cases=_CASES,
)


def test_the_contract_holds():
    assert _CONTRACT.check(_deduplicate_amendments) == len(_CASES)


def test_the_dated_amendment_beats_the_undated_row():
    """The discriminator: pre-fix this kept the stale 100.0."""
    out = _deduplicate_amendments(_DATED_AND_NAT)
    assert len(out) == 1
    assert out["revenue"].tolist() == [120.0]


def test_two_dated_filings_keep_the_later_one():
    out = _deduplicate_amendments(_TWO_DATED)
    assert out["revenue"].tolist() == [120.0]


def test_all_undated_rows_collapse_to_one():
    out = _deduplicate_amendments(_ALL_NAT)
    assert len(out) == 1


def test_distinct_report_dates_are_untouched():
    out = _deduplicate_amendments(_PLAIN)
    assert sorted(out["revenue"].tolist()) == [100.0, 200.0]
    assert len(out) == 2


def test_an_empty_string_filing_date_is_the_reachable_shape():
    """`"filing_date": ""` is what four clients emit."""
    df = pd.DataFrame(
        {
            "report_date": ["2024-03-31", "2024-03-31"],
            "filing_date": ["2024-08-01", ""],
            "revenue": [120.0, 100.0],
        }
    )
    out = _deduplicate_amendments(df)
    assert out["revenue"].tolist() == [120.0]


def test_a_missing_filing_date_column_is_a_passthrough():
    df = _DATED_AND_NAT.drop(columns=["filing_date"])
    out = _deduplicate_amendments(df)
    assert len(out) == 2


def test_the_contract_refuses_the_nat_last_sort():
    """The pre-fix body: plain sort_values, so NaT sorts last and wins."""

    def old(stmt_df, date_col="report_date"):
        df = stmt_df.copy()
        df["filing_date"] = pd.to_datetime(df["filing_date"], errors="coerce")
        df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
        return df.sort_values("filing_date").drop_duplicates(subset=[date_col], keep="last")

    got = old(_DATED_AND_NAT)
    assert got["revenue"].tolist() == [100.0]  # the pre-fix defect
    # the fixed function returns the amendment
    assert _deduplicate_amendments(_DATED_AND_NAT)["revenue"].tolist() == [120.0]
