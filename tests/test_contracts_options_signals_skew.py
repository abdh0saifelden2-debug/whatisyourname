"""R489: two-hundred-and-eighty-first contract -- the three `options_signals`
helpers the R352 contract left unpinned: `_compute_iv_skew`,
`_interpolate_iv_at_delta` and `_compute_implied_default_probability` (plus the
step-level survival of a strike-less puts frame).

**DEFECT FOUND AND FIXED (R489): a puts chain without a `strike` column raised
`KeyError` out of the step.**

`_compute_iv_skew` checked `puts_df.empty` and `"impliedVolatility" not in
columns` and then did `valid["moneyness"] = (valid["strike"] / spot)` with **no
guard on `strike`**. Its sibling `_interpolate_iv_at_delta` (same file, 100
lines above) guards exactly that and returns `None`. So a chain carrying IV but
no strike raised `KeyError: 'strike'`, and it escaped `compute_options_signals`
(measured: the step raised instead of returning its result). In production
`main.py` catches the exception and logs it at **DEBUG**, so ONE missing vendor
column silently dropped **all seven** options signals (PCR, risk reversal, skew,
VIX term structure, SKEW, VRP, implied PD) for that run. Added the guard.

Measured and pinned:

* `_compute_iv_skew` on a puts frame with only `impliedVolatility` -> **`None`**
  (pre-fix: `KeyError`);
* the full step with such a puts frame -> **available True**, `error ""`,
  `put_call_ratio 0.4667`, `iv_skew None` -- the other six signals survive;
* a well-formed chain is unchanged: strikes `[86, 88, 90, 96, 99, 104]` with IV
  `[0.45, 0.42, 0.40, 0.30, 0.28, 0.27]` at spot 100 -> **1.4941**, and the step
  reports `skew 1.4941`, `rr -0.024771`;
* `_compute_iv_skew` edges: empty frame, no `impliedVolatility`, no `strike`,
  fewer than three valid rows -> None;
* `_interpolate_iv_at_delta`: empty frame or one missing `strike` or
  `impliedVolatility` -> None; a single row -> None (it returns the nearest IV
  when only one survives the delta scatter, see the code);
* `_compute_implied_default_probability`: bad inputs (None frame, spot 0, T 0,
  missing `strike`) -> the all-None dict; a price above `K*D` is range-rejected;
  a three-strike deep-OTM chain -> **0.024438** with `implied_pd_strike 80.0`
  and `implied_pd_n_strikes 3`.

**Discriminating case:** the missing-`strike` puts frame must return `None`
rather than raise (pre-fix: `KeyError: 'strike'`).

NOT pinned here (R352 owns them): `_bs_delta_call`, `_compute_put_call_ratio`,
`_compute_variance_risk_premium`, and the network fetchers.
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.features.options_signals import (
    OptionsInputs,
    _compute_implied_default_probability,
    _compute_iv_skew,
    _interpolate_iv_at_delta,
    compute_options_signals,
)

_NO_STRIKE = pd.DataFrame(
    {"impliedVolatility": [0.3, 0.35, 0.4, 0.5], "volume": [100, 200, 300, 100]}
)
_NO_IV = pd.DataFrame({"strike": [86.0, 88.0, 90.0], "volume": [1, 2, 3]})
_WELL_FORMED = pd.DataFrame(
    {
        "strike": [86.0, 88.0, 90.0, 96.0, 99.0, 104.0],
        "impliedVolatility": [0.45, 0.42, 0.40, 0.30, 0.28, 0.27],
        "volume": [100.0] * 6,
    }
)
_CALLS = pd.DataFrame(
    {
        "strike": [90.0, 100.0, 110.0],
        "impliedVolatility": [0.3, 0.28, 0.32],
        "volume": [500, 600, 400],
    }
)
_CACHE = pd.DataFrame({"close": [100.0] * 5})

_SKEW_CASES = ((_NO_STRIKE, 100.0), (_WELL_FORMED, 100.0), (_NO_IV, 100.0))

_SKEW_CONTRACT = Contract(
    name="_compute_iv_skew",
    requires=None,
    ensures=lambda args, _kwargs, result: _skew_ok(result, args[0]),
    cases=_SKEW_CASES,
)


def _skew_ok(result, frame) -> bool:
    if frame is _WELL_FORMED:
        return result is not None and abs(result - 1.4941) < 1e-3
    # the discriminator: no `strike` (or no IV) is None, not a KeyError
    return result is None


def test_the_skew_contract_holds():
    assert _SKEW_CONTRACT.check(_compute_iv_skew) == 3


def test_the_missing_strike_returns_none():
    assert _compute_iv_skew(_NO_STRIKE, 100.0) is None


def test_the_skew_guards():
    assert _compute_iv_skew(pd.DataFrame(), 100.0) is None
    assert _compute_iv_skew(_NO_IV, 100.0) is None
    thin = _WELL_FORMED.iloc[:2]
    assert _compute_iv_skew(thin, 100.0) is None


def test_the_well_formed_chain_still_skews():
    assert abs(_compute_iv_skew(_WELL_FORMED, 100.0) - 1.4941) < 1e-3


def test_the_step_survives_a_strike_less_puts_frame():
    inp = OptionsInputs(
        nearest_expiry="2025-01-17", calls=_CALLS, puts=_NO_STRIKE, time_to_expiry=0.1
    )
    _out, res = compute_options_signals(_CACHE, "TEST", options_data=inp)
    assert res.available is True
    assert res.error == ""
    assert abs(res.put_call_ratio - 0.4667) < 1e-3
    assert res.iv_skew is None


def test_the_well_formed_step_reports_the_skew():
    inp = OptionsInputs(
        nearest_expiry="2025-01-17", calls=_CALLS, puts=_WELL_FORMED, time_to_expiry=0.1
    )
    _out, res = compute_options_signals(_CACHE, "TEST", options_data=inp)
    assert abs(res.iv_skew - 1.4941) < 1e-3
    assert abs(res.risk_reversal_25d + 0.024771) < 1e-4


def test_the_interpolation_guards():
    assert _interpolate_iv_at_delta(pd.DataFrame(), 100.0, 1.0, 0.25) is None
    assert _interpolate_iv_at_delta(_NO_STRIKE, 100.0, 1.0, 0.25) is None
    assert _interpolate_iv_at_delta(_NO_IV, 100.0, 1.0, 0.25) is None
    one_row = _WELL_FORMED.iloc[:1]
    assert _interpolate_iv_at_delta(one_row, 100.0, 1.0, 0.25) is None


def test_the_implied_default_probability():
    bad = _compute_implied_default_probability(None, 100.0, 1.0)
    assert bad["implied_pd_tail"] is None and bad["implied_pd_n_strikes"] == 0
    assert _compute_implied_default_probability(_NO_STRIKE, 100.0, 1.0)["implied_pd_tail"] is None
    assert _compute_implied_default_probability(_WELL_FORMED, 0.0, 1.0)["implied_pd_tail"] is None
    deep = pd.DataFrame(
        {"strike": [80.0, 85.0, 89.0], "lastPrice": [1.0, 2.0, 3.0], "openInterest": [10, 10, 10]}
    )
    got = _compute_implied_default_probability(deep, 100.0, 1.0)
    assert abs(got["implied_pd_tail"] - 0.024438) < 1e-6
    assert got["implied_pd_strike"] == 80.0
    assert got["implied_pd_n_strikes"] == 3
    # a price above K*D is range-rejected, not averaged in
    bad_quote = pd.DataFrame({"strike": [80.0], "lastPrice": [1000.0], "openInterest": [10]})
    assert _compute_implied_default_probability(bad_quote, 100.0, 1.0)["implied_pd_tail"] is None


def test_the_contract_refuses_the_unguarded_mutation():
    """The pre-fix `_compute_iv_skew`: no `strike` guard."""

    def unguarded(puts_df, spot):
        iv_col = "impliedVolatility"
        if puts_df.empty or iv_col not in puts_df.columns:
            return None
        valid = puts_df[puts_df[iv_col].notna() & (puts_df[iv_col] > 0.01)].copy()
        if len(valid) < 3:
            return None
        valid["moneyness"] = (valid["strike"] / spot).astype(float)
        return 0.0

    raised = False
    try:
        unguarded(_NO_STRIKE, 100.0)
    except KeyError as exc:
        raised = "strike" in str(exc)
    assert raised, "the mutant must raise KeyError on the strike-less frame"
    try:
        _SKEW_CONTRACT.check(unguarded)
    except ContractViolation:
        # INTENTIONAL: the clause requires None (or the real value); the
        # mutant raises instead.
        pass
    else:
        raise AssertionError("the clause accepted the unguarded body")
    # the real module does not raise on the same frame
    assert _compute_iv_skew(_NO_STRIKE, 100.0) is None
