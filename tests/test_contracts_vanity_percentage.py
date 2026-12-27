"""R451: two-hundred-and-forty-third contract -- `analysis.vanity.
compute_vanity_percentage`, the legacy vanity percentage and its component
columns.

The body copies the frame and attaches:

1. the four legacy components: `vanity_exec_comp_excess` (`_exec_comp_excess`:
   `exec_comp - |net_income| * threshold/100`, clipped >= 0, NaN when an input
   is missing), `vanity_sga_bloat` (`_sga_bloat_v2`), `vanity_buyback_waste`,
   `vanity_marketing_excess` (`_marketing_excess`: excess clipped >= 0, only
   when `company_survival_mode_flag == 1`, else 0.0; NaN when an input is
   missing);
2. `vanity_total_spend` = the sum of the components (NaN-filled as 0), **NaN
   where no component is present** (`any_component` guard);
3. `vanity_percentage` = `total / revenue * 100`, inf replaced with NaN,
   **clipped to [0, 100]**, and NaN wherever `revenue` is NaN or
   `|revenue| <= EPSILON` (the `denom_ok` guard);
4. `is_missing_vanity_percentage` = `vp.isna().astype(int)`;
5. the input frame is NOT mutated.

Measured and pinned (3-row frame: exec_comp 100, net_income 1000, revenue
[1000, 0, 1000]):

* row 0: exec excess **50.0**, total 50.0, percentage **5.0**;
* row 1 (revenue 0): the denominator guard -> percentage **NaN** (total still
  50.0);
* row 2 (exec_comp NaN): all components NaN -> total **NaN**, percentage NaN;
* the clip: exec_comp 5000 -> excess **4950.0** (5000 - the 50 threshold) over
  revenue 1000 -> the raw 495% clips to **100.0**, missing flag 0;
* marketing 200 / revenue 1000: **survival flag 1 -> excess 100.0, total 100.0,
  pct 10.0**; flag 0 -> excess **0.0**, total 0.0, pct 0.0;
* no excess (exec 10 vs threshold 50) -> total 0.0, percentage **0.0**;
* negative revenue -> **0.0** (`abs(revenue) > EPSILON` holds; the clip floors
  the negative ratio);
* an empty frame -> the columns exist with zero rows; a frame missing every
  input -> all components NaN, total NaN, percentage NaN.

**Discriminating cases:** the denominator guard (revenue 0 -> NaN), the
any-component guard (all-NaN -> NaN total), the [0, 100] clip, the
survival-gated marketing excess, and the abs() revenue test.

NOT pinned here: `compute_vanity_score` (v2) and the rest of the module.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.vanity import compute_vanity_percentage
from operator1.contracts import Contract, ContractViolation

_DF = pd.DataFrame(
    {
        "exec_compensation": [100.0, 100.0, np.nan],
        "net_income": [1000.0, 1000.0, 1000.0],
        "revenue": [1000.0, 0.0, 1000.0],
        "company_survival_mode_flag": [0, 0, 0],
    }
)
_CLIP = pd.DataFrame({"exec_compensation": [5000.0], "net_income": [1000.0], "revenue": [1000.0]})
_MKT = pd.DataFrame(
    {
        "marketing_expense": [200.0, 200.0],
        "revenue": [1000.0, 1000.0],
        "company_survival_mode_flag": [1, 0],
    }
)
_NO_EXCESS = pd.DataFrame(
    {"exec_compensation": [10.0], "net_income": [1000.0], "revenue": [1000.0]}
)
_NEG_REV = pd.DataFrame(
    {"exec_compensation": [100.0], "net_income": [1000.0], "revenue": [-1000.0]}
)
_MISSING = pd.DataFrame({"x": [1.0, 2.0]})
_EMPTY = pd.DataFrame()

_CASES = (_DF, _CLIP, _MKT, _NO_EXCESS, _NEG_REV, _MISSING, _EMPTY)
_VANITY_COLS = [
    "vanity_exec_comp_excess",
    "vanity_sga_bloat",
    "vanity_buyback_waste",
    "vanity_marketing_excess",
    "vanity_total_spend",
    "vanity_percentage",
    "is_missing_vanity_percentage",
]


def _cols_equal(got: pd.DataFrame, exp: pd.DataFrame) -> bool:
    if len(got) != len(exp):
        return False
    for c in _VANITY_COLS:
        a = got[c].reset_index(drop=True)
        b = exp[c].reset_index(drop=True)
        for x, y in zip(a, b, strict=False):
            if pd.isna(x) and pd.isna(y):
                continue
            if pd.isna(x) != pd.isna(y):
                return False
            if abs(float(x) - float(y)) > 1e-9:
                return False
    return True


# Hand-computed expected (total_spend, vanity_percentage, is_missing) per case.
_EXPECTED = {
    id(_DF): ([50.0, 50.0, None], [5.0, None, None], [0, 1, 1]),
    id(_CLIP): ([4950.0], [100.0], [0]),
    id(_MKT): ([100.0, 0.0], [10.0, 0.0], [0, 0]),
    id(_NO_EXCESS): ([0.0], [0.0], [0]),
    id(_NEG_REV): ([50.0], [0.0], [0]),
    id(_MISSING): ([None, None], [None, None], [1, 1]),
    id(_EMPTY): ([], [], []),
}


def _matches(got: pd.DataFrame, key: int) -> bool:
    exp_total, exp_pct, exp_missing = _EXPECTED[key]
    for col, exp in (
        ("vanity_total_spend", exp_total),
        ("vanity_percentage", exp_pct),
        ("is_missing_vanity_percentage", exp_missing),
    ):
        series = got[col].reset_index(drop=True)
        if len(series) != len(exp):
            return False
        for x, y in zip(series, exp, strict=False):
            if y is None:
                if not pd.isna(x):
                    return False
            elif pd.isna(x) or abs(float(x) - float(y)) > 1e-9:
                return False
    return True


VANITY_CONTRACT = Contract(
    name="compute_vanity_percentage",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(result, id(args[0])),
    cases=_CASES,
)


def test_the_contract_table_covers_every_case():
    assert set(_EXPECTED) == {id(df) for df in _CASES}


def test_the_vanity_contract_holds():
    assert VANITY_CONTRACT.check(compute_vanity_percentage) == len(_CASES)


def test_the_component_values():
    r = compute_vanity_percentage(_DF)
    assert r["vanity_exec_comp_excess"].iloc[0] == 50.0
    assert r["vanity_total_spend"].iloc[0] == 50.0
    assert r["vanity_percentage"].iloc[0] == 5.0


def test_the_denominator_guard():
    r = compute_vanity_percentage(_DF)
    # revenue 0 -> percentage NaN, total still present
    assert pd.isna(r["vanity_percentage"].iloc[1])
    assert r["vanity_total_spend"].iloc[1] == 50.0
    # all inputs NaN -> total NaN
    assert pd.isna(r["vanity_total_spend"].iloc[2])
    assert pd.isna(r["vanity_percentage"].iloc[2])


def test_the_clip_to_one_hundred():
    r = compute_vanity_percentage(_CLIP)
    assert r["vanity_percentage"].iloc[0] == 100.0
    assert r["is_missing_vanity_percentage"].iloc[0] == 0


def test_the_survival_gated_marketing_excess():
    r = compute_vanity_percentage(_MKT)
    assert r["vanity_marketing_excess"].iloc[0] == 100.0
    assert r["vanity_marketing_excess"].iloc[1] == 0.0
    assert r["vanity_percentage"].iloc[0] == 10.0
    assert r["vanity_percentage"].iloc[1] == 0.0


def test_the_no_excess_and_negative_revenue():
    r = compute_vanity_percentage(_NO_EXCESS)
    assert r["vanity_total_spend"].iloc[0] == 0.0
    assert r["vanity_percentage"].iloc[0] == 0.0
    r2 = compute_vanity_percentage(_NEG_REV)
    assert r2["vanity_percentage"].iloc[0] == 0.0


def test_the_input_frame_is_not_mutated():
    before = list(_DF.columns)
    compute_vanity_percentage(_DF)
    assert list(_DF.columns) == before


def test_the_contract_refuses_the_no_clip_mutation():
    def no_clip(
        df: pd.DataFrame,
        exec_comp_threshold: float = 5.0,
        sga_bloat_factor: float = 1.2,
        marketing_threshold: float = 10.0,
    ):
        """Bad: skips the [0, 100] clip so the percentage can exceed 100."""
        from operator1.analysis.vanity import (
            EPSILON,
            _buyback_waste,
            _exec_comp_excess,
            _marketing_excess,
            _sga_bloat_v2,
        )

        result = df.copy()
        result["vanity_exec_comp_excess"] = _exec_comp_excess(result, exec_comp_threshold)
        result["vanity_sga_bloat"] = _sga_bloat_v2(result, sga_bloat_factor)
        result["vanity_buyback_waste"] = _buyback_waste(result)
        result["vanity_marketing_excess"] = _marketing_excess(result, marketing_threshold)
        comps = [
            "vanity_exec_comp_excess",
            "vanity_sga_bloat",
            "vanity_buyback_waste",
            "vanity_marketing_excess",
        ]
        total = pd.Series(0.0, index=result.index)
        any_c = pd.Series(False, index=result.index)
        for c in comps:
            any_c = any_c | result[c].notna()
            total = total + result[c].fillna(0)
        result["vanity_total_spend"] = total.where(any_c, other=np.nan)
        revenue = result.get("revenue", pd.Series(np.nan, index=result.index))
        denom_ok = revenue.notna() & (revenue.abs() > EPSILON)
        with np.errstate(divide="ignore", invalid="ignore"):
            vp = result["vanity_total_spend"] / revenue * 100
            vp = vp.replace([np.inf, -np.inf], np.nan)
        result["vanity_percentage"] = vp.where(denom_ok, other=np.nan)
        result["is_missing_vanity_percentage"] = result["vanity_percentage"].isna().astype(int)
        return result

    assert not _matches(no_clip(_CLIP), id(_CLIP))
    try:
        VANITY_CONTRACT.check(no_clip)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body without the clip.
        pass
    else:
        raise AssertionError("the clause accepted a body without the clip")


def test_the_contract_refuses_the_no_denominator_guard_mutation():
    def no_guard(
        df: pd.DataFrame,
        exec_comp_threshold: float = 5.0,
        sga_bloat_factor: float = 1.2,
        marketing_threshold: float = 10.0,
    ):
        """Bad: drops the denom_ok guard so revenue 0 -> inf/nan percentage."""
        from operator1.analysis.vanity import (
            _buyback_waste,
            _exec_comp_excess,
            _marketing_excess,
            _sga_bloat_v2,
        )

        result = df.copy()
        result["vanity_exec_comp_excess"] = _exec_comp_excess(result, exec_comp_threshold)
        result["vanity_sga_bloat"] = _sga_bloat_v2(result, sga_bloat_factor)
        result["vanity_buyback_waste"] = _buyback_waste(result)
        result["vanity_marketing_excess"] = _marketing_excess(result, marketing_threshold)
        comps = [
            "vanity_exec_comp_excess",
            "vanity_sga_bloat",
            "vanity_buyback_waste",
            "vanity_marketing_excess",
        ]
        total = pd.Series(0.0, index=result.index)
        any_c = pd.Series(False, index=result.index)
        for c in comps:
            any_c = any_c | result[c].notna()
            total = total + result[c].fillna(0)
        result["vanity_total_spend"] = total.where(any_c, other=np.nan)
        revenue = result.get("revenue", pd.Series(np.nan, index=result.index))
        with np.errstate(divide="ignore", invalid="ignore"):
            vp = result["vanity_total_spend"] / revenue * 100
        vp = vp.clip(lower=0, upper=100)
        result["vanity_percentage"] = vp
        result["is_missing_vanity_percentage"] = vp.isna().astype(int)
        return result

    assert not _matches(no_guard(_DF), id(_DF))
    try:
        VANITY_CONTRACT.check(no_guard)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body without the denominator guard.
        pass
    else:
        raise AssertionError("the clause accepted a body without the denominator guard")
