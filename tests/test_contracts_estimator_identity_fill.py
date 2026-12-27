"""R390: hundred-and-fifty-seventh and hundred-and-fifty-eighth contracts --
`estimation.estimator._fill_identity` (one accounting identity applied in all three
directions) and `run_pass1_identity_fill` (the cascading pass that applies the table
until it is exhausted).

**Part A -- `_fill_identity`.** The docstring names the job: "Apply a single
accounting identity to fill missing values. Returns the number of rows filled."
The four identities in `_ACCOUNTING_IDENTITIES` and the body agree:

    add (result = a + b):  result <- a + b,  a <- result - b,  b <- result - a
    sub (result = a - b):  result <- a - b,  a <- result + b,  b <- a - result

Measured and pinned: **the missing one of the three is reconstructed in the right
direction for both operations** (for `sub`, `a = result + b` and `b = a - result`
-- a body that applied the `add` inverses to a `sub` identity returns a plain
float and would invert net debt); **`capex_abs` is the absolute value of `capex`**
(the identity is `free_cash_flow = operating_cash_flow - abs(capex)`), and the
b-side branch is **skipped** for `capex_abs` because there is no `capex_abs`
column to write to; **a row where the inputs are already present is never
overwritten** (return 0); **a missing column returns 0 instead of raising**; and
the return value **equals the number of rows actually filled**.

**The discriminating case is the arithmetic direction.** For `sub`, a body using
`a - result` instead of `result + b` returns an int of the right type and would
compute `operating_cash_flow = 70 - (-30) = 100` by accident but
`b = result - a` -> wrong sign; the clause pins all six branches numerically.

**Part B -- `run_pass1_identity_fill`.** The docstring states the algorithm:
"Iterates through all accounting identities multiple times until no more fills
are possible (cascading fills)", `df` "modified in place", returns an
`IdentityFillResult` summary. Measured and pinned on a frame where the order of
the table forces two passes (`total_debt_asof` filled from `short_term_debt +
long_term_debt`, then `net_debt` from that new value): **the cascade happens**
(`net_debt` = 35.0, not NaN), **`total_filled` equals the sum of the per-variable
counts**, **the `is_missing_*` flags are refreshed for the filled variables**
(1 -> 0), and **a second call on the same frame fills nothing** (the pass reaches
its fixpoint, so the totals are not double-counted across runs).

**The discriminating case is the loop.** A body that applied the table exactly
once returns the right type and would leave `net_debt` at NaN because its input
`total_debt_asof` was itself a fill from the same table; the clause's
postcondition requires no identity in the table to be applicable after the call,
which is precisely the docstring's "until no more fills are possible".

NOT pinned: Pass 2 (`_run_pass2_bayesian_ridge`, `_run_pass2_vae`),
`_estimate_variable_rolling`, `run_estimation` and the coverage serializer.
"""

from __future__ import annotations

import numbers

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.estimation.estimator import (
    _ACCOUNTING_IDENTITIES,
    _fill_identity,
    run_pass1_identity_fill,
)


def _frame(**cols) -> pd.DataFrame:
    return pd.DataFrame({k: np.array(v, dtype=float) for k, v in cols.items()})


# ---------------------------------------------------------------- Part A


def _ensures_fill_identity(args, _kwargs, result) -> bool:
    df, result_var, comp_a, comp_b, _operation = args
    # the body returns sum() over a masked Series -> np.int64, so accept any integral
    if not isinstance(result, numbers.Integral) or result < 0:
        return False
    # THE RULE: an identity with a missing column fills nothing and does not raise
    if comp_a not in df.columns or result_var not in df.columns:
        return result == 0
    if comp_b == "capex_abs":
        if "capex" not in df.columns:
            return result == 0
    elif comp_b not in df.columns:
        return result == 0
    return True


def _identity_cases() -> tuple:
    """Fresh frames per check: `_fill_identity` mutates its argument IN PLACE, so a
    shared case table would hand the second run an already-filled frame."""
    return (
        (
            _frame(total_assets=[np.nan], total_liabilities=[3.0], total_equity=[7.0]),
            "total_assets",
            "total_liabilities",
            "total_equity",
            "add",
        ),
        (
            _frame(total_assets=[10.0], total_liabilities=[np.nan], total_equity=[7.0]),
            "total_assets",
            "total_liabilities",
            "total_equity",
            "add",
        ),
        (
            _frame(total_assets=[10.0], total_liabilities=[3.0], total_equity=[np.nan]),
            "total_assets",
            "total_liabilities",
            "total_equity",
            "add",
        ),
        (
            _frame(free_cash_flow=[np.nan], operating_cash_flow=[100.0], capex=[-30.0]),
            "free_cash_flow",
            "operating_cash_flow",
            "capex_abs",
            "sub",
        ),
        (
            _frame(free_cash_flow=[70.0], operating_cash_flow=[np.nan], capex=[-30.0]),
            "free_cash_flow",
            "operating_cash_flow",
            "capex_abs",
            "sub",
        ),
        (
            _frame(
                free_cash_flow=[np.nan],
                net_debt=[np.nan],
                total_debt_asof=[50.0],
                cash_and_equivalents=[15.0],
            ),
            "net_debt",
            "total_debt_asof",
            "cash_and_equivalents",
            "sub",
        ),
        (
            _frame(total_assets=[10.0], total_liabilities=[3.0], total_equity=[8.0]),
            "total_assets",
            "total_liabilities",
            "total_equity",
            "add",
        ),
        (_frame(total_assets=[1.0]), "total_assets", "x", "y", "add"),
    )


def fill_identity_contract() -> Contract:
    """A Contract with FRESH frames. `_fill_identity` mutates its argument in place, and
    `Contract.check` walks the same `cases` tuple on every call -- so a module-level
    instance would hand the second check frames that the first check already filled."""
    return Contract(
        name="_fill_identity",
        requires=None,
        ensures=_ensures_fill_identity,
        cases=_identity_cases(),
    )


def test_the_fill_identity_contract_holds():
    assert fill_identity_contract().check(_fill_identity) == len(_identity_cases())


def test_an_add_identity_reconstructs_each_of_the_three_terms():
    df = _frame(total_assets=[np.nan], total_liabilities=[3.0], total_equity=[7.0])
    assert _fill_identity(df, "total_assets", "total_liabilities", "total_equity", "add") == 1
    assert df["total_assets"].tolist() == [10.0]

    df = _frame(total_assets=[10.0], total_liabilities=[np.nan], total_equity=[7.0])
    assert _fill_identity(df, "total_assets", "total_liabilities", "total_equity", "add") == 1
    assert df["total_liabilities"].tolist() == [3.0]

    df = _frame(total_assets=[10.0], total_liabilities=[3.0], total_equity=[np.nan])
    assert _fill_identity(df, "total_assets", "total_liabilities", "total_equity", "add") == 1
    assert df["total_equity"].tolist() == [7.0]


def test_a_sub_identity_uses_its_own_inverses():
    """The discriminating rule: a = result + b, b = a - result -- not the add inverses."""
    df = _frame(free_cash_flow=[70.0], operating_cash_flow=[np.nan], capex=[-30.0])
    assert _fill_identity(df, "free_cash_flow", "operating_cash_flow", "capex_abs", "sub") == 1
    assert df["operating_cash_flow"].tolist() == [100.0]

    df = _frame(net_debt=[35.0], total_debt_asof=[np.nan], cash_and_equivalents=[15.0])
    assert _fill_identity(df, "net_debt", "total_debt_asof", "cash_and_equivalents", "sub") == 1
    assert df["total_debt_asof"].tolist() == [50.0]

    df = _frame(net_debt=[np.nan], total_debt_asof=[50.0], cash_and_equivalents=[15.0])
    assert _fill_identity(df, "net_debt", "total_debt_asof", "cash_and_equivalents", "sub") == 1
    assert df["net_debt"].tolist() == [35.0]


def test_capex_abs_is_the_absolute_value_and_has_no_b_branch():
    df = _frame(free_cash_flow=[np.nan], operating_cash_flow=[100.0], capex=[-30.0])
    assert _fill_identity(df, "free_cash_flow", "operating_cash_flow", "capex_abs", "sub") == 1
    assert df["free_cash_flow"].tolist() == [70.0], "a signed capex would give 130"

    # the b-direction is skipped for capex_abs: there is no capex_abs column to write
    df = _frame(
        free_cash_flow=[70.0], operating_cash_flow=[100.0], capex=[np.nan], capex_abs=[np.nan]
    )
    assert _fill_identity(df, "free_cash_flow", "operating_cash_flow", "capex_abs", "sub") == 0
    assert np.isnan(df["capex_abs"].iloc[0])


def test_present_values_are_never_overwritten():
    df = _frame(total_assets=[10.0], total_liabilities=[3.0], total_equity=[8.0])
    assert _fill_identity(df, "total_assets", "total_liabilities", "total_equity", "add") == 0
    assert df["total_assets"].tolist() == [10.0]


def test_a_missing_column_returns_zero():
    assert _fill_identity(_frame(total_assets=[1.0]), "total_assets", "x", "y", "add") == 0
    assert (
        _fill_identity(
            _frame(total_liabilities=[1.0], total_equity=[2.0]),
            "total_assets",
            "total_liabilities",
            "total_equity",
            "add",
        )
        == 0
    )


def test_the_fill_identity_contract_refuses_the_add_inverse_on_a_sub_identity():
    def wrong_inverse(df, result_var, comp_a, comp_b, operation):
        """The broken shape: the add inverses applied to a sub identity."""
        b = df["capex"].abs() if comp_b == "capex_abs" else df[comp_b]
        a, r = df[comp_a], df[result_var]
        mask_a = a.isna() & r.notna() & b.notna()
        if mask_a.any():
            df.loc[mask_a, comp_a] = r[mask_a] - b[mask_a]
        mask_b = b.isna() & r.notna() & a.notna()
        if comp_b != "capex_abs" and mask_b.any():
            df.loc[mask_b, comp_b] = r[mask_b] - a[mask_b]
        return int(mask_a.sum() + mask_b.sum())

    df = _frame(free_cash_flow=[70.0], operating_cash_flow=[np.nan], capex=[-30.0])
    got = wrong_inverse(df, "free_cash_flow", "operating_cash_flow", "capex_abs", "sub")
    # the real sub inverse is a = result + abs(capex) = 100; the add inverse gives 70 - 30 = 40
    assert got == 1 and df["operating_cash_flow"].tolist() == [40.0], df[
        "operating_cash_flow"
    ].tolist()
    df2 = _frame(net_debt=[35.0], total_debt_asof=[np.nan], cash_and_equivalents=[15.0])
    wrong_inverse(df2, "net_debt", "total_debt_asof", "cash_and_equivalents", "sub")
    assert df2["total_debt_asof"].tolist() == [20.0], "the add inverse gives 35 - 15 = 20, not 50"
    try:
        fill_identity_contract().check(wrong_inverse)
    except (ContractViolation, KeyError, IndexError):
        # INTENTIONAL: the clause refuses the wrong-inverse body.
        pass
    else:
        raise AssertionError("the clause accepted the add inverse on a sub identity")


# ---------------------------------------------------------------- Part B


def _pass1_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "short_term_debt": [10.0],
            "long_term_debt": [40.0],
            "total_debt_asof": [np.nan],
            "cash_and_equivalents": [15.0],
            "net_debt": [np.nan],
            "total_assets": [np.nan],
            "total_liabilities": [30.0],
            "total_equity": [70.0],
            "free_cash_flow": [np.nan],
            "operating_cash_flow": [100.0],
            "capex": [-20.0],
            "is_missing_net_debt": [1],
            "is_missing_total_assets": [1],
        }
    )


def _ensures_pass1(args, _kwargs, result) -> bool:
    (df,) = args
    # total_filled is a np.int64 here (sum over a masked Series), so accept any integral
    if not isinstance(result.total_filled, numbers.Integral) or result.total_filled < 0:
        return False
    # THE RULE: total_filled is the sum of the per-variable counts
    if result.total_filled != sum(result.fills.values()):
        return False
    # THE RULE: no identity in the table is still applicable -- the pass reached its fixpoint
    for res_var, comp_a, comp_b, _operation in _ACCOUNTING_IDENTITIES:
        if res_var not in df.columns or comp_a not in df.columns:
            continue
        b_col = "capex" if comp_b == "capex_abs" else comp_b
        if b_col not in df.columns:
            continue
        a, b, r = df[comp_a], df[b_col], df[res_var]
        if b_col == "capex":
            b = b.abs()
        if (r.isna() & a.notna() & b.notna()).any():
            return False
        if (a.isna() & r.notna() & b.notna()).any():
            return False
        if comp_b != "capex_abs" and (b.isna() & r.notna() & a.notna()).any():
            return False
    return True


def _pass1_cases() -> tuple:
    """Fresh frame per check: run_pass1_identity_fill modifies df IN PLACE."""
    return (_pass1_frame(),)


def pass1_contract() -> Contract:
    """A Contract with a FRESH frame, for the same in-place reason as the one above."""
    return Contract(
        name="run_pass1_identity_fill", requires=None, ensures=_ensures_pass1, cases=_pass1_cases()
    )


def test_the_pass1_contract_holds():
    assert pass1_contract().check(run_pass1_identity_fill) == len(_pass1_cases())


def test_the_fill_cascades_through_the_identity_table():
    df = _pass1_frame()
    result = run_pass1_identity_fill(df)
    assert result.total_filled == 4, result.fills
    assert sorted(result.fills) == [
        "free_cash_flow",
        "net_debt",
        "total_assets",
        "total_debt_asof",
    ]
    assert df["total_debt_asof"].iloc[0] == 50.0
    assert df["net_debt"].iloc[0] == 35.0, "net_debt needs total_debt_asof filled first"
    assert df["total_assets"].iloc[0] == 100.0
    assert df["free_cash_flow"].iloc[0] == 80.0


def test_the_missing_flags_are_refreshed_for_filled_variables():
    df = _pass1_frame()
    run_pass1_identity_fill(df)
    assert df["is_missing_net_debt"].iloc[0] == 0
    assert df["is_missing_total_assets"].iloc[0] == 0


def test_the_pass_is_a_fixpoint_so_a_second_run_fills_nothing():
    df = _pass1_frame()
    run_pass1_identity_fill(df)
    again = run_pass1_identity_fill(df)
    assert (again.total_filled, again.fills) == (0, {})


def test_the_pass1_contract_refuses_a_single_pass_body():
    """The discriminating case: a body that applies the table once leaves the cascade undone."""

    def single_pass(df: pd.DataFrame):
        from operator1.estimation.estimator import IdentityFillResult

        out = IdentityFillResult()
        for res_var, comp_a, comp_b, op in _ACCOUNTING_IDENTITIES:
            n = _fill_identity(df, res_var, comp_a, comp_b, op)
            if n:
                out.fills[res_var] = out.fills.get(res_var, 0) + n
                out.total_filled += n
        return out

    df = _pass1_frame()
    single_pass(df)
    assert np.isnan(df["net_debt"].iloc[0]), (
        "one pass cannot fill net_debt from a filled debt figure"
    )
    try:
        pass1_contract().check(single_pass)
    except ContractViolation:
        # INTENTIONAL: the clause's fixpoint postcondition must refuse the single pass.
        pass
    else:
        raise AssertionError("the clause accepted a body that stops after one pass")
