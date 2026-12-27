"""R454: two-hundred-and-forty-sixth contract -- `analysis.survival_mode.
compute_country_survival_flag`, the daily country survival flag.

The body reads the `country_survival` config (credit_spread_pct 5.0,
unemployment_rise_pct 3.0, unemployment_rise_months 6, yield_curve_slope -0.5,
fx_volatility_pct 20.0) and builds a **condition per available proxy**:

* `credit_spread` present -> `notna & (credit_spread > credit_spread_pct)`;
* `unemployment_rate` present -> `notna & (unemployment_rate - unemployment_rate
  .shift(months*21) > unemployment_rise_pct)` (the shift lookback is 126 days
  for the default 6 months);
* `yield_curve_slope` present -> `notna & (yield_curve_slope < slope threshold)`;
* `fx_volatility` present -> `notna & (fx_volatility > fx_volatility_pct)`;
* the conditions are OR-ed; the flag is `combined.astype(int)`, named
  `country_survival_mode_flag`;
* **no proxy columns -> a zero series** of the same index/name.

Measured and pinned (4-row frames, thresholds above):

* credit spread [4.0, 6.0, 5.0, NaN] -> **[0, 1, 0, 0]** (strict `>`: 5.0 does
  NOT trigger; NaN does not trigger);
* yield curve [-0.4, -0.6, -0.5, NaN] -> **[0, 1, 0, 0]** (strict `<`);
* fx vol [19.0, 21.0, 20.0, NaN] -> **[0, 1, 0, 0]**;
* the combined frame (credit spread + fx vol) -> **[0, 1, 1, 0]** (the OR);
* a frame with no proxy columns -> **[0, 0, 0, 0]**, name
  `country_survival_mode_flag`, dtype int64;
* the unemployment rise: a series flat 0 for 63 rows, 2.5 for 63 more, then
  5.0 for 14 -> **14 rows triggered, the first at index 126** (the 126-day
  shift; a 63-day lookback would trigger nothing).

**Discriminating cases:** the strict boundaries (5.0, -0.5, 20.0 do not
trigger), the NaN rows, the OR combination, the no-proxy zero default and the
unemployment shift lookback.

NOT pinned here: `compute_survival_flags` and the rest of the module.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.survival_mode import compute_country_survival_flag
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
_CREDIT = pd.DataFrame({"credit_spread": [4.0, 6.0, 5.0, np.nan]}, index=_IDX)
_YC = pd.DataFrame({"yield_curve_slope": [-0.4, -0.6, -0.5, np.nan]}, index=_IDX)
_FX = pd.DataFrame({"fx_volatility": [19.0, 21.0, 20.0, np.nan]}, index=_IDX)
_COMBINED = pd.DataFrame(
    {
        "credit_spread": [4.0, 6.0, 4.0, 4.0],
        "fx_volatility": [19.0, 19.0, 21.0, 19.0],
    },
    index=_IDX,
)
_NO_PROXY = pd.DataFrame({"x": [1, 2, 3, 4]}, index=_IDX)
# A gradual rise: flat 0 for 63 rows, 2.5 for the next 63, then 5.0 for 14.
# The 126-day change jumps > 3 only at index 126 (14 rows); a 63-day lookback
# sees a change of 2.5 then 2.5 and triggers nothing.
_UNEMP = pd.DataFrame(
    {"unemployment_rate": np.concatenate([np.zeros(63), np.full(63, 2.5), np.full(14, 5.0)])}
)

_EXPECTED = {
    id(_CREDIT): [0, 1, 0, 0],
    id(_YC): [0, 1, 0, 0],
    id(_FX): [0, 1, 0, 0],
    id(_COMBINED): [0, 1, 1, 0],
    id(_NO_PROXY): [0, 0, 0, 0],
}
_CASES = tuple((df, _CFG) for df in (_CREDIT, _YC, _FX, _COMBINED, _NO_PROXY, _UNEMP))


def _matches(result: pd.Series, df: pd.DataFrame) -> bool:
    if result.name != "country_survival_mode_flag":
        return False
    if df is _UNEMP:
        return int(result.sum()) == 14 and int(np.argmax(result.values)) == 126
    exp = _EXPECTED.get(id(df))
    if exp is None:
        return False
    return list(result) == exp and result.dtype == np.int64


COUNTRY_CONTRACT = Contract(
    name="compute_country_survival_flag",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(result, args[0]),
    cases=_CASES,
)


def test_the_country_flag_contract_holds():
    assert COUNTRY_CONTRACT.check(compute_country_survival_flag) == len(_CASES)


def test_the_credit_spread_strict_boundary():
    r = compute_country_survival_flag(_CREDIT, _CFG)
    assert list(r) == [0, 1, 0, 0]
    assert r.name == "country_survival_mode_flag"


def test_the_yield_curve_and_fx_vol():
    assert list(compute_country_survival_flag(_YC, _CFG)) == [0, 1, 0, 0]
    assert list(compute_country_survival_flag(_FX, _CFG)) == [0, 1, 0, 0]


def test_the_or_combination():
    assert list(compute_country_survival_flag(_COMBINED, _CFG)) == [0, 1, 1, 0]


def test_the_no_proxy_default():
    r = compute_country_survival_flag(_NO_PROXY, _CFG)
    assert list(r) == [0, 0, 0, 0]
    assert r.name == "country_survival_mode_flag"
    assert r.dtype == np.int64


def test_the_unemployment_shift_lookback():
    r = compute_country_survival_flag(_UNEMP, _CFG)
    assert int(r.sum()) == 14
    assert int(np.argmax(r.values)) == 126


def test_the_contract_refuses_the_inclusive_credit_mutation():
    def inclusive_credit(df: pd.DataFrame, config=None):
        """Bad: uses >= at the credit spread boundary, so 5.0 triggers."""
        if config is None:
            config = _CFG
        cs_cfg = config.get("country_survival", {})
        conds = []
        threshold = cs_cfg.get("credit_spread_pct", 5.0)
        if "credit_spread" in df.columns:
            cs = df["credit_spread"]
            conds.append(cs.notna() & (cs >= threshold))
        if not conds:
            return pd.Series(0, index=df.index, name="country_survival_mode_flag")
        combined = conds[0]
        flag = combined.astype(int)
        flag.name = "country_survival_mode_flag"
        return flag

    assert not _matches(inclusive_credit(_CREDIT, _CFG), _CREDIT)
    try:
        COUNTRY_CONTRACT.check(inclusive_credit)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse an inclusive credit boundary.
        pass
    else:
        raise AssertionError("the clause accepted an inclusive credit boundary")


def test_the_contract_refuses_the_wrong_shift_mutation():
    def wrong_shift(df: pd.DataFrame, config=None):
        """Bad: uses a 63-day lookback instead of months*21 (126)."""
        if config is None:
            config = _CFG
        cs_cfg = config.get("country_survival", {})
        conds = []
        if "unemployment_rate" in df.columns:
            unemp = df["unemployment_rate"]
            lookback = 63  # MUTATION
            change = unemp - unemp.shift(lookback)
            thr = cs_cfg.get("unemployment_rise_pct", 3.0)
            conds.append(change.notna() & (change > thr))
        if not conds:
            return pd.Series(0, index=df.index, name="country_survival_mode_flag")
        flag = conds[0].astype(int)
        flag.name = "country_survival_mode_flag"
        return flag

    assert not _matches(wrong_shift(_UNEMP, _CFG), _UNEMP)
    try:
        COUNTRY_CONTRACT.check(wrong_shift)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the wrong shift lookback.
        pass
    else:
        raise AssertionError("the clause accepted a wrong shift lookback")
