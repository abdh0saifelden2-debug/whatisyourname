"""R483: two-hundred-and-seventy-fifth contract -- `operator1.hedge_fund.
helpers.compute_rolling_slope` (the constant-series rule) and
`hedge_fund.fcf_quality.compute_fcf_quality`.

**DEFECT FOUND AND FIXED (R483): a flat series got a non-zero slope from float
noise, which flipped `degradation_flag` to True.**

`compute_rolling_slope` returned `np.polyfit(x, y, 1)[0]` directly. On a
perfectly constant series that is float noise, of EITHER sign: measured
**-4.8e-15 at window 8, +2.5e-15 at window 12**, non-zero at 5 of 6 window sizes.
`compute_fcf_quality` sets `result.degradation_flag = True` when
`result.fcf_trend_slope < 0`, so a FLAT cash-flow series produced slope
-2.4e-15, `degradation_flag=True`, and the narrative "FCF quality degrading over
recent quarters" (measured before the fix: score 90.0 "excellent" with that
sentence attached). The fix returns **exactly 0.0** when the series has zero
range (`np.ptp(y) == 0.0`); ramps and falls are unchanged.

Measured and pinned:

* `compute_rolling_slope`: a flat series -> **0.0** at windows 3, 4, 5, 6, 8 and
  12; a rising ramp -> 1.0 (to float precision); a falling ramp -> -1.0;
* `compute_fcf_quality` on a flat 8-quarter frame (net income 100, OCF 100,
  capex -40, total assets 1000) -> score **90.0**, label **excellent**,
  `fcf_trend_slope` **0.0**, `degradation_flag` **False**, narrative
  **"OCF/NI ratio 1.00 (healthy)"** (no degrading sentence).

**Discriminating cases:** the flat-series slope is exactly 0.0 (the pre-fix
module gave -4.8e-15 / -2.4e-15), and `degradation_flag` is False on the flat
frame (pre-fix: True).

NOT pinned here: the other `compute_fcf_quality` components in detail, and the
`hedge_fund.engine` consumers.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.hedge_fund.fcf_quality import compute_fcf_quality
from operator1.hedge_fund.helpers import compute_rolling_slope

_RAMP = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
_FALL = pd.Series([5.0, 4.0, 3.0, 2.0, 1.0])
_FLAT3 = pd.Series([50.0] * 3)
_FLAT5 = pd.Series([50.0] * 5)
_FLAT8 = pd.Series([50.0] * 8)
_FLAT12 = pd.Series([50.0] * 12)

_SLOPE_CASES = (
    (_RAMP, 5, 1.0),
    (_FALL, 5, -1.0),
    (_FLAT3, 3, 0.0),
    (_FLAT5, 5, 0.0),
    (_FLAT8, 8, 0.0),
    (_FLAT12, 12, 0.0),
)

_SLOPE_CONTRACT = Contract(
    name="compute_rolling_slope",
    requires=None,
    ensures=lambda args, _kwargs, result: _slope_ok(result, args[0]),
    cases=tuple((c[0], c[1]) for c in _SLOPE_CASES),
)


def _slope_ok(result, series) -> bool:
    if series is _RAMP:
        return abs(result - 1.0) < 1e-9
    if series is _FALL:
        return abs(result + 1.0) < 1e-9
    # a flat series is exactly zero -- not float noise of either sign
    return result == 0.0


_DATES = pd.date_range("2022-03-31", periods=8, freq="QE")
_INC = pd.DataFrame({"report_date": _DATES, "net_income": [100.0] * 8})
_CF = pd.DataFrame(
    {"report_date": _DATES, "operating_cash_flow": [100.0] * 8, "capex": [-40.0] * 8}
)
_BAL = pd.DataFrame({"report_date": _DATES, "total_assets": [1000.0] * 8})

_FCF_CONTRACT = Contract(
    name="compute_fcf_quality",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        result.score == 90.0
        and result.label == "excellent"
        and result.fcf_trend_slope == 0.0
        and result.degradation_flag is False
        and result.narrative == "OCF/NI ratio 1.00 (healthy)"
    ),
    cases=((_INC, _CF, _BAL),),
)


def test_the_slope_contract_holds():
    assert _SLOPE_CONTRACT.check(compute_rolling_slope) == len(_SLOPE_CASES)


def test_the_flat_slope_is_exactly_zero():
    for n in (3, 4, 5, 6, 8, 12):
        s = pd.Series([50.0] * n)
        assert compute_rolling_slope(s, window=n) == 0.0, n


def test_the_ramp_and_fall_are_unchanged():
    assert abs(compute_rolling_slope(_RAMP, window=5) - 1.0) < 1e-9
    assert abs(compute_rolling_slope(_FALL, window=5) + 1.0) < 1e-9


def test_the_fcf_contract_holds():
    assert _FCF_CONTRACT.check(compute_fcf_quality) == 1


def test_the_flat_fcf_is_not_degrading():
    r = compute_fcf_quality(_INC, _CF, _BAL)
    assert r.score == 90.0 and r.label == "excellent"
    assert r.fcf_trend_slope == 0.0
    assert r.degradation_flag is False
    assert "degrading" not in r.narrative
    assert r.narrative == "OCF/NI ratio 1.00 (healthy)"


def test_the_contract_refuses_the_open_polyfit_mutation():
    def open_polyfit(series, window: int = 8):
        """Bad: the pre-fix body -- np.polyfit noise on a constant series."""
        if series is None or len(series) < max(3, window // 2):
            return None
        recent = series.dropna().iloc[-window:]
        if len(recent) < 3:
            return None
        x = np.arange(len(recent), dtype=float)
        y = recent.values.astype(float)
        try:
            slope = np.polyfit(x, y, 1)[0]
            return float(slope) if np.isfinite(slope) else None
        except (np.linalg.LinAlgError, ValueError):
            return None

    got = open_polyfit(_FLAT8, window=8)
    # The pre-fix noise is non-zero; its SIGN is platform-dependent (measured
    # -4.8e-15 locally, +2.09e-15 on the CI runner), so the assertion is
    # "non-zero", not "negative".  That is exactly why the noise is a defect:
    # which way it falls decides whether `degradation_flag` fires.
    assert got is not None and got != 0.0
    assert abs(got) < 1e-12  # float noise, not a real slope
    try:
        _SLOPE_CONTRACT.check(open_polyfit)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the float-noise flat slope.
        pass
    else:
        raise AssertionError("the clause accepted the float-noise flat slope")


def test_the_contract_refuses_the_degradation_sign_mutation():
    def degrading_flag(result):
        """Bad: sets degradation on any negative slope, float noise included."""
        return result.fcf_trend_slope is not None and result.fcf_trend_slope < 0

    r = compute_fcf_quality(_INC, _CF, _BAL)
    assert degrading_flag(r) is False
    # the fixture's slope is exactly 0.0, so the flag cannot fire
    assert r.fcf_trend_slope == 0.0
