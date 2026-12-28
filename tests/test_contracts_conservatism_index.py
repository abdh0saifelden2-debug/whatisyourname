"""R482: two-hundred-and-seventy-fourth contract -- `operator1.hedge_fund.
accruals_forensics._compute_accounting_conservatism` (and the RAM guard of
`_compute_real_activities_manipulation`).

**DEFECT FOUND AND FIXED (R482): the conservatism index degenerated to +/-1 on a
2-point group.**

`_compute_accounting_conservatism` splits quarters into positive and negative
return groups and takes `corr(ret, ni_change)` in each, then
`index = corr_neg - corr_pos`. Its guard was `pos_mask.sum() < 2 or
neg_mask.sum() < 2` -- but a **Pearson correlation over two points is +/-1 by
construction** (`corr([1,2],[5,9]) == 0.9999999999999999`). So a 2-quarter group
made the index exactly +/-1 from group SIZE, not from the data: measured on a
real 8-quarter frame (2 positive / 3 negative quarters) the positive
correlation was **1.0** and the returned index was **-0.2142 "aggressive"**.
The fix raises the guard to **3 per group** (a correlation needs 3 points to be
defined) and the degenerate frame now returns **{}**.

Contracts pinned:

* `_compute_accounting_conservatism(income_df, cache)`: `{}` when there is no
  cache, no `return_1d` column, fewer than 4 net-income quarters, fewer than 3
  earnings changes, or fewer than 63 daily returns. Quarterly return =
  `resample("QE").sum()`; the index is `corr(ret, ni_change)` in the negative
  group minus the positive group, **clipped to [-1, 1]**; label
  **conservative above 0.15, aggressive below -0.15, else neutral**.
* `_compute_real_activities_manipulation`: `{}` when the common index of
  revenue/total_assets/operating_cash_flow has fewer than 6 rows; otherwise the
  three OLS regressions (df >= 2 each) and the `abs(residual) * 200` composite.

Measured and pinned:

* a 20-quarter frame (both groups >= 3) -> an index (0.6409, "conservative");
* the 8-quarter frame with **2 positive / 3 negative** quarters -> **{}** (was
  -0.2142 "aggressive" before the fix);
* no cache -> `{}`; fewer than 4 quarters -> `{}`; a cache with fewer than 63
  returns -> `{}`
* RAM: a 14-quarter frame renders the five keys (score 0.5, type "clean"); a
  4-row frame -> `{}`.

**Discriminating cases:** the 2-point group (must be `{}`, and the pre-fix
module returned a value), the 0.15 label bands and the RAM `< 6` guard.

NOT pinned here: `_compute_dechow_f_score` (R364) and `compute_accruals_forensics`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.hedge_fund.accruals_forensics import (
    _compute_accounting_conservatism,
    _compute_real_activities_manipulation,
)

# 8 quarters -> 7 changes; with the returns below, 2 positive / 3 negative.
_DATES8 = pd.date_range("2023-03-31", periods=8, freq="QE")
_INCOME8 = pd.DataFrame(
    {"report_date": _DATES8, "net_income": [100.0, 102.0, 101.0, 99.0, 97.0, 96.0, 95.0, 94.0]}
)
_IDX_RET = pd.date_range("2022-01-03", periods=600, freq="B")
_CACHE_RET = pd.DataFrame(
    {"return_1d": np.random.default_rng(0).normal(0.0003, 0.01, 600)}, index=_IDX_RET
)

# 20 quarters so both groups can reach 3 observations.
_DATES20 = pd.date_range("2019-03-31", periods=20, freq="QE")
_RNG = np.random.default_rng(3)
_NI20 = 100 * np.cumprod(1 + _RNG.normal(0.01, 0.03, 20))
_INCOME20 = pd.DataFrame({"report_date": _DATES20, "net_income": _NI20})
_IDX_RET20 = pd.date_range("2018-01-01", periods=1600, freq="B")
_CACHE20 = pd.DataFrame({"return_1d": _RNG.normal(0.0003, 0.01, 1600)}, index=_IDX_RET20)

_SHORT_INCOME = _INCOME8.iloc[:3]  # 3 quarters -> < 4
_SHORT_CACHE = pd.DataFrame({"return_1d": [0.01] * 30}, index=_IDX_RET[:30])

# RAM frames: 14 quarterly rows.
_D14 = pd.date_range("2021-03-31", periods=14, freq="QE")
_RNG2 = np.random.default_rng(5)
_REV = 100 + np.arange(14) * 3 + _RNG2.normal(0, 2, 14)
_INCOME_RAM = pd.DataFrame(
    {
        "report_date": _D14,
        "revenue": _REV,
        "cost_of_revenue": _REV * 0.5,
        "sga_expenses": _REV * 0.1,
        "rd_expenses": _REV * 0.05,
        "net_income": _REV * 0.1,
    }
)
_BALANCE_RAM = pd.DataFrame(
    {
        "report_date": _D14,
        "total_assets": 1000 + np.arange(14) * 10,
        "inventory": 100 + _RNG2.normal(0, 5, 14),
    }
)
_CASHFLOW_RAM = pd.DataFrame(
    {"report_date": _D14, "operating_cash_flow": 20 + _RNG2.normal(0, 3, 14)}
)


def _conservatism_ok(result, args) -> bool:
    income, cache = args
    if cache is None:
        return result == {}
    if income is _INCOME8:
        # the degenerate 2-point group -> no index
        return result == {}
    if income is _SHORT_INCOME:
        return result == {}
    if cache is _SHORT_CACHE:
        return result == {}
    # the legitimate 20-quarter frame returns a keyed index
    return (
        set(result) == {"index", "label"}
        and -1.0 <= result["index"] <= 1.0
        and result["label"] in {"conservative", "aggressive", "neutral"}
    )


_CONS_CONTRACT = Contract(
    name="_compute_accounting_conservatism",
    requires=None,
    ensures=lambda args, _kwargs, result: _conservatism_ok(result, args),
    cases=(
        (_INCOME20, _CACHE20),
        (_INCOME8, _CACHE_RET),
        (_INCOME8, None),
        (_SHORT_INCOME, _CACHE_RET),
        (_INCOME8, _SHORT_CACHE),
    ),
)


def _ram_ok(result, args) -> bool:
    income = args[0]
    if income is _INCOME_RAM:
        return set(result) == {
            "score",
            "abnormal_cfo",
            "abnormal_production",
            "abnormal_discretionary",
            "type",
        }
    return result == {}


_RAM_CONTRACT = Contract(
    name="_compute_real_activities_manipulation",
    requires=None,
    ensures=lambda args, _kwargs, result: _ram_ok(result, args),
    cases=(
        (_INCOME_RAM, _BALANCE_RAM, _CASHFLOW_RAM),
        (_INCOME_RAM.iloc[:4], _BALANCE_RAM.iloc[:4], _CASHFLOW_RAM.iloc[:4]),
    ),
)


def test_the_conservatism_contract_holds():
    assert _CONS_CONTRACT.check(_compute_accounting_conservatism) == 5


def test_the_conservatism_index_on_a_real_frame():
    r = _compute_accounting_conservatism(_INCOME20, _CACHE20)
    assert set(r) == {"index", "label"}
    assert abs(r["index"] - 0.6409) < 0.02
    assert r["label"] == "conservative"


def test_the_two_point_group_is_not_an_index():
    # measured pre-fix: index -0.2142, "aggressive", with corr_pos == 1.0
    assert _compute_accounting_conservatism(_INCOME8, _CACHE_RET) == {}


def test_the_guards():
    assert _compute_accounting_conservatism(_INCOME8, None) == {}
    assert _compute_accounting_conservatism(_SHORT_INCOME, _CACHE_RET) == {}
    assert _compute_accounting_conservatism(_INCOME8, _SHORT_CACHE) == {}


def test_the_ram_contract_holds():
    assert _RAM_CONTRACT.check(_compute_real_activities_manipulation) == 2


def test_the_ram_values():
    r = _compute_real_activities_manipulation(_INCOME_RAM, _BALANCE_RAM, _CASHFLOW_RAM)
    assert abs(r["score"] - 0.5) < 0.05
    assert r["type"] == "clean"
    assert abs(r["abnormal_cfo"] - 0.0011) < 0.002
    short = _compute_real_activities_manipulation(
        _INCOME_RAM.iloc[:4], _BALANCE_RAM.iloc[:4], _CASHFLOW_RAM.iloc[:4]
    )
    assert short == {}


def test_the_contract_refuses_the_two_point_guard_mutation():
    def two_point(income_df, cache=None):
        """Bad: the pre-fix `< 2` per-group guard -- a 2-point corr is +/-1."""
        if cache is None or "return_1d" not in cache.columns:
            return {}
        from operator1.hedge_fund.helpers import extract_quarterly_series

        ni = extract_quarterly_series(income_df, "net_income", 12)
        if len(ni) < 4:
            return {}
        ni_change = ni.pct_change(fill_method=None).dropna()
        if len(ni_change) < 3:
            return {}
        returns = cache["return_1d"].dropna()
        if len(returns) < 63:
            return {}
        q_returns = returns.resample("QE").sum()
        common = ni_change.index.intersection(q_returns.index)
        if len(common) < 3:
            return {}
        ret_c = q_returns.loc[common].astype(float)
        ni_c = ni_change.loc[common].astype(float)
        pos = ret_c > 0
        neg = ret_c <= 0
        if pos.sum() < 2 or neg.sum() < 2:
            return {}
        cp = float(ret_c[pos].corr(ni_c[pos])) if pos.sum() >= 2 else 0.0
        cn = float(ret_c[neg].corr(ni_c[neg])) if neg.sum() >= 2 else 0.0
        if np.isnan(cp):
            cp = 0.0
        if np.isnan(cn):
            cn = 0.0
        index = max(-1.0, min(1.0, cn - cp))
        label = "conservative" if index > 0.15 else "aggressive" if index < -0.15 else "neutral"
        return {"index": round(index, 4), "label": label}

    got = two_point(_INCOME8, _CACHE_RET)
    assert got != {} and abs(got["index"]) > 0.1
    try:
        _CONS_CONTRACT.check(two_point)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the degenerate 2-point index.
        pass
    else:
        raise AssertionError("the clause accepted the degenerate 2-point index")
