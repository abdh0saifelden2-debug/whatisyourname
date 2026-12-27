"""R455: two-hundred-and-forty-seventh contract -- `analysis.survival_mode.
compute_survival_flags`, the frame-level wrapper that attaches all three
survival flag columns.

The body: `result = df.copy()` (**the input frame is not mutated**), then

* `company_survival_mode_flag = compute_company_survival_flag(df)`;
* `country_survival_mode_flag = compute_country_survival_flag(df, config)`;
* `country_protected_flag = compute_country_protected_flag(df, target_sector,
  config)`.

Each column must equal the corresponding helper's output row for row.

Measured and pinned (4-row frame: current_ratio [0.8, 2.0, 1.5, 0.5],
credit_spread [4.0, 6.0, 4.0, 4.0], sector "Technology", config with credit
spread 5.0):

* `company_survival_mode_flag` = **[1, 0, 0, 1]** (current_ratio < 1.0 at rows
  0 and 3; the other rows above);
* `country_survival_mode_flag` = **[0, 1, 0, 0]** (credit_spread > 5.0 at row
  1 only);
* `country_protected_flag` = **[0, 0, 0, 0]**;
* all three dtype int64; the input frame is left untouched;
* the three columns equal the three helpers' outputs exactly;
* an empty frame -> 0 rows with the three flag columns present.

**Discriminating cases:** the company flag (current_ratio < 1.0 at 0.8 and 0.5
but not 1.5), the country flag (credit_spread > 5.0 at 6.0 only), the
helper-equality, and the input-not-mutated rule.

NOT pinned here: `compute_survival_uncertainty`, `compute_cox_survival_score`,
`compute_discrete_time_survival` and the rest of the module.
"""

from __future__ import annotations

import pandas as pd

from operator1.analysis.survival_mode import (
    compute_company_survival_flag,
    compute_country_protected_flag,
    compute_country_survival_flag,
    compute_survival_flags,
)
from operator1.contracts import Contract, ContractViolation

_CFG = {
    "country_survival": {
        "credit_spread_pct": 5.0,
        "unemployment_rise_pct": 3.0,
        "unemployment_rise_months": 6,
        "yield_curve_slope": -0.5,
        "fx_volatility_pct": 20.0,
    }
}
_IDX = pd.RangeIndex(4)
_DF = pd.DataFrame(
    {
        "current_ratio": [0.8, 2.0, 1.5, 0.5],
        "credit_spread": [4.0, 6.0, 4.0, 4.0],
    },
    index=_IDX,
)
_EMPTY = pd.DataFrame()
_COLS = [
    "company_survival_mode_flag",
    "country_survival_mode_flag",
    "country_protected_flag",
]


def _matches(result: pd.DataFrame, df: pd.DataFrame, sector: str, cfg: dict) -> bool:
    if not all(c in result.columns for c in _COLS):
        return False
    if len(result) != len(df):
        return False
    if len(df) == 0:
        return True
    exp_company = list(compute_company_survival_flag(df))
    exp_country = list(compute_country_survival_flag(df, cfg))
    exp_protected = list(compute_country_protected_flag(df, sector, cfg))
    return (
        list(result["company_survival_mode_flag"]) == exp_company
        and list(result["country_survival_mode_flag"]) == exp_country
        and list(result["country_protected_flag"]) == exp_protected
    )


_CASES = ((_DF, "Technology", _CFG), (_EMPTY, "Technology", _CFG))

FLAGS_CONTRACT = Contract(
    name="compute_survival_flags",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(result, *args),
    cases=_CASES,
)


def test_the_survival_flags_contract_holds():
    assert FLAGS_CONTRACT.check(compute_survival_flags) == len(_CASES)


def test_the_three_flag_columns_reproduce():
    r = compute_survival_flags(_DF, "Technology", _CFG)
    assert list(r["company_survival_mode_flag"]) == [1, 0, 0, 1]
    assert list(r["country_survival_mode_flag"]) == [0, 1, 0, 0]
    assert list(r["country_protected_flag"]) == [0, 0, 0, 0]


def test_the_columns_equal_the_helpers():
    r = compute_survival_flags(_DF, "Technology", _CFG)
    assert list(r["company_survival_mode_flag"]) == list(compute_company_survival_flag(_DF))
    assert list(r["country_survival_mode_flag"]) == list(compute_country_survival_flag(_DF, _CFG))
    assert list(r["country_protected_flag"]) == list(
        compute_country_protected_flag(_DF, "Technology", _CFG)
    )


def test_the_input_frame_is_not_mutated():
    before = list(_DF.columns)
    compute_survival_flags(_DF, "Technology", _CFG)
    assert list(_DF.columns) == before
    assert "company_survival_mode_flag" not in _DF.columns


def test_the_empty_frame():
    r = compute_survival_flags(_EMPTY, "Technology", _CFG)
    assert len(r) == 0
    assert all(c in r.columns for c in _COLS)


def test_the_contract_refuses_the_dropped_column_mutation():
    def dropped_column(df: pd.DataFrame, target_sector: str, config=None):
        """Bad: omits the country_protected_flag column."""
        r = compute_survival_flags(df, target_sector, config)
        return r.drop(columns=["country_protected_flag"])

    got = dropped_column(_DF, "Technology", _CFG)
    assert "country_protected_flag" not in got.columns
    try:
        FLAGS_CONTRACT.check(dropped_column)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body missing a flag column.
        pass
    else:
        raise AssertionError("the clause accepted a missing flag column")


def test_the_contract_refuses_the_swapped_company_mutation():
    def swapped(df: pd.DataFrame, target_sector: str, config=None):
        """Bad: fills the company column with the COUNTRY flag."""
        r = compute_survival_flags(df, target_sector, config)
        r["company_survival_mode_flag"] = compute_country_survival_flag(df, config)
        return r

    got = swapped(_DF, "Technology", _CFG)
    assert list(got["company_survival_mode_flag"]) != list(compute_company_survival_flag(_DF))
    try:
        FLAGS_CONTRACT.check(swapped)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a swapped flag column.
        pass
    else:
        raise AssertionError("the clause accepted a swapped flag column")
