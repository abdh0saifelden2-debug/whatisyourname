"""R477: two-hundred-and-sixty-ninth contract -- `operator1.features.
macro_alignment._compute_inflation_daily` and `_compute_real_return`.

**DEFECT FOUND AND FIXED (R477): the inflation drag was 100x too large.**

The two sides of `real_return_1d = return_1d - inflation_rate_daily_equivalent`
carried different units:

* `inflation_rate_yoy` is **percent per year** -- every producer returns percent:
  `clients/macro_fredapi.py` converts the CPI index with `pct_change(12) * 100`
  ("we need the inflation rate ~2.7% (YoY % change)"), the World Bank series is
  `FP.CPI.TOTL.ZG`, and `features/macro_quadrant.py` compares it against
  `inflation_target = 2.0` percent.
* `return_1d` is a **fraction** -- `close.pct_change()` in
  `features/derived_variables.py`.

`_compute_inflation_daily` divided the percent by 365 only
(`inflation_rate_yoy / 365`), so the daily-equivalent stayed 100x too big.
Measured on a realistic frame (2.5%/yr inflation, a +10%/yr stock): the daily
equivalent was **0.006849** instead of 0.0000685, `real_return_1d` summed to
**-1.6238** instead of +0.0781, and
`analysis/ethical_filters.compute_purchasing_power_filter` returned
**"FAIL - Nominal gain, real loss"** for a stock that gained 10% against 2.5%
inflation -- the exact filter this column exists to inform. The fix adds the
`/ 100.0`.

Measured and pinned:

* `_compute_inflation_daily` on `inflation_rate_yoy = 2.5` -> the daily
  equivalent is **6.849e-05** (`2.5 / 100 / 365`), and the `is_missing_*` flag
  is 0; a NaN input still gives NaN with the missing flag 1; a frame without the
  column -> all-NaN and the flag 1;
* `_compute_real_return`: a 0.0004 daily return minus 6.849e-05 ->
  **0.000331507**; a missing `return_1d` column -> all NaN;
* the end-to-end consumer: a 252-row +10%/yr close with 2.5% inflation ->
  `real_return` **0.0781** and verdict **PASS** (pre-fix: -1.6238 and FAIL).

**Discriminating cases:** the 100x factor (the daily equivalent 6.849e-05, not
0.006849) and the filter verdict PASS (not FAIL).

NOT pinned here: `align_macro_to_daily`, `merge_macro_onto_target` (R475 pins
the alignment helpers).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.ethical_filters import compute_purchasing_power_filter
from operator1.contracts import Contract, ContractViolation
from operator1.features.macro_alignment import (
    _compute_inflation_daily,
    _compute_real_return,
)

_DAILY_PCT = 2.5 / 100.0 / 365.0  # 6.849e-05

_INFL = pd.DataFrame({"inflation_rate_yoy": [2.5, 3.0, np.nan], "return_1d": [0.01, 0.02, 0.03]})
_NO_INFL = pd.DataFrame({"x": [1.0, 2.0]})
_MACRO = pd.DataFrame({"inflation_rate_daily_equivalent": [_DAILY_PCT, _DAILY_PCT]})
_TARGET = pd.DataFrame({"return_1d": [0.0004, 0.0004]})
_TARGET_EMPTY = pd.DataFrame()

# The end-to-end frame: 252 rows, close +10% over the year, 2.5% inflation.
_CLOSE = pd.Series(np.linspace(100, 110, 252))
_RET = _CLOSE.pct_change(fill_method=None)


def _close_enough(a: float, b: float, tol: float = 1e-12) -> bool:
    if pd.isna(a) and pd.isna(b):
        return True
    if pd.isna(a) or pd.isna(b):
        return False
    return abs(float(a) - float(b)) <= tol


def _infl_ok(result: pd.DataFrame, argv) -> bool:
    if argv is _NO_INFL:
        return (
            result["inflation_rate_daily_equivalent"].isna().all()
            and (result["is_missing_inflation_rate_daily_equivalent"] == 1).all()
        )
    vals = result["inflation_rate_daily_equivalent"].tolist()
    flags = result["is_missing_inflation_rate_daily_equivalent"].tolist()
    return (
        _close_enough(vals[0], _DAILY_PCT)
        and _close_enough(vals[1], 3.0 / 100.0 / 365.0)
        and pd.isna(vals[2])
        and flags == [0, 0, 1]
    )


_INFL_CONTRACT = Contract(
    name="_compute_inflation_daily",
    requires=None,
    ensures=lambda args, _kwargs, result: _infl_ok(result, args[0]),
    cases=((_INFL,), (_NO_INFL,)),
)


def _real_ok(result: pd.DataFrame, target) -> bool:
    if target is _TARGET_EMPTY:
        return result["real_return_1d"].isna().all()
    vals = result["real_return_1d"].tolist()
    return (
        _close_enough(vals[0], 0.0004 - _DAILY_PCT)
        and _close_enough(vals[1], 0.0004 - _DAILY_PCT)
        and (result["is_missing_real_return_1d"] == 0).all()
    )


_REAL_CONTRACT = Contract(
    name="_compute_real_return",
    requires=None,
    ensures=lambda args, _kwargs, result: _real_ok(result, args[1]),
    cases=((_MACRO, _TARGET), (_MACRO, _TARGET_EMPTY)),
)


def test_the_inflation_contract_holds():
    assert _INFL_CONTRACT.check(_compute_inflation_daily) == 2


def test_the_daily_equivalent_is_a_fraction_not_a_percent():
    out = _compute_inflation_daily(_INFL.copy())
    vals = out["inflation_rate_daily_equivalent"].tolist()
    assert abs(vals[0] - 2.5 / 100.0 / 365.0) < 1e-12
    assert abs(vals[1] - 3.0 / 100.0 / 365.0) < 1e-12
    assert pd.isna(vals[2])
    assert out["is_missing_inflation_rate_daily_equivalent"].tolist() == [0, 0, 1]


def test_the_daily_equivalent_is_not_100x():
    out = _compute_inflation_daily(_INFL.copy())
    # the pre-fix value was 2.5/365 = 0.006849 -- 100x the fixed one
    assert out["inflation_rate_daily_equivalent"].iloc[0] < 1e-4


def test_the_missing_column_case():
    out = _compute_inflation_daily(_NO_INFL.copy())
    assert out["inflation_rate_daily_equivalent"].isna().all()
    assert (out["is_missing_inflation_rate_daily_equivalent"] == 1).all()


def test_the_real_return_contract_holds():
    assert _REAL_CONTRACT.check(_compute_real_return) == 2


def test_the_real_return_values():
    out = _compute_real_return(_MACRO.copy(), _TARGET)
    assert abs(out["real_return_1d"].iloc[0] - (0.0004 - _DAILY_PCT)) < 1e-12
    assert (out["is_missing_real_return_1d"] == 0).all()


def test_the_missing_return_column_case():
    out = _compute_real_return(_MACRO.copy(), _TARGET_EMPTY)
    assert out["real_return_1d"].isna().all()


def test_the_purchasing_power_verdict_flips_to_pass():
    out = _compute_inflation_daily(pd.DataFrame({"inflation_rate_yoy": [2.5] * 252}))
    macro = _compute_real_return(
        pd.DataFrame({"inflation_rate_daily_equivalent": out["inflation_rate_daily_equivalent"]}),
        pd.DataFrame({"return_1d": _RET}),
    )
    cache = pd.DataFrame({"close": _CLOSE, "real_return_1d": macro["real_return_1d"]})
    res = compute_purchasing_power_filter(cache)
    assert res["verdict"] == "PASS", res["verdict"]
    assert abs(res["real_return"] - 0.0781) < 0.002


def test_the_contract_refuses_the_percent_daily_mutation():
    def percent_daily(aligned: pd.DataFrame) -> pd.DataFrame:
        """Bad: the pre-fix form -- the percent is divided by 365 only."""
        if "inflation_rate_yoy" in aligned.columns:
            aligned["inflation_rate_daily_equivalent"] = aligned["inflation_rate_yoy"] / 365.0
            aligned["is_missing_inflation_rate_daily_equivalent"] = (
                aligned["inflation_rate_daily_equivalent"].isna().astype(int)
            )
        else:
            aligned["inflation_rate_daily_equivalent"] = np.nan
            aligned["is_missing_inflation_rate_daily_equivalent"] = 1
        return aligned

    got = percent_daily(_INFL.copy())
    assert got["inflation_rate_daily_equivalent"].iloc[0] > 1e-4  # 100x
    try:
        _INFL_CONTRACT.check(percent_daily)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the 100x percent value.
        pass
    else:
        raise AssertionError("the clause accepted the 100x percent value")


def test_the_contract_refuses_the_no_missing_flag_mutation():
    def no_flag(aligned: pd.DataFrame) -> pd.DataFrame:
        """Bad: writes the column but never the is_missing flag."""
        out = _compute_inflation_daily(aligned)
        out["is_missing_inflation_rate_daily_equivalent"] = 0  # MUTATION
        return out

    got = no_flag(_INFL.copy())
    assert got["is_missing_inflation_rate_daily_equivalent"].tolist() == [0, 0, 0]
    try:
        _INFL_CONTRACT.check(no_flag)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the missing-flag lie.
        pass
    else:
        raise AssertionError("the clause accepted the missing-flag lie")
