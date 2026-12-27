"""R352: hundred-and-seventeenth contract -- `options_signals`: the Black-Scholes call
delta, the put/call volume ratio and the variance risk premium.

The three docstrings state their rules:

    _bs_delta_call: "Approximate Black-Scholes call delta ... S: spot price, K: strike,
    T: time to expiry in years, sigma: implied volatility (annualized), r: risk-free rate"
    and the body guards `T <= 0 or sigma <= 0 or S <= 0 or K <= 0 -> 0.0`.

    _compute_put_call_ratio: "Put volume / call volume ratio, or None if insufficient
    data." with `min_volume=100` and "cap at 5.0 for extreme bearish" when `call_vol == 0`.

    _compute_variance_risk_premium: "Compute variance risk premium: IV^2 - RV^2
    (annualized). Positive = market expects more volatility than recently realized."

Measured and pinned:

* **BS delta**: any of `S`, `K`, `T`, `sigma` <= 0 returns **0.0**; an ATM call
  (`S == K`) is **0.6368** (near the 0.5-0.64 range a real BS delta gives at r=5%), an
  ITM call (120 vs 100) is **0.8965** and an OTM call (80 vs 100) is **0.2219** -- the
  monotonicity holds;
* **put/call ratio**: `{1000, 500}` calls against `{500, 100}` puts gives **0.4**
  (`600/1500`); **no `volume` column in either frame returns None** (insufficient data);
  **both volumes below `min_volume` returns None**; and **a zero call volume returns the
  documented cap 5.0** rather than dividing by zero;
* **variance risk premium**: `iv30=0.25, rv=0.20` gives **0.0225** (`0.0625 - 0.04`); a
  `None` input or a value below 0.001 returns **None**.

**The discriminating case is the zero-call-volume cap.** A body that divided
`put_vol / call_vol` unconditionally would raise ZeroDivisionError (or return `inf`) where
the docstring says **"cap at 5.0 for extreme bearish"**. The clause pins the 5.0.

NOT pinned here: `_interpolate_iv_at_delta`, `_compute_implied_default_probability`,
`_compute_iv_skew` and the network fetchers (`_fetch_vix_term_structure`,
`_fetch_skew_index`).
"""

from __future__ import annotations

import math

import pandas as pd
from scipy.stats import norm

from operator1.contracts import Contract, ContractViolation
from operator1.features.options_signals import (
    _bs_delta_call,
    _compute_put_call_ratio,
    _compute_variance_risk_premium,
)


def _ensures_bs_delta(args, _kwargs, result) -> bool:
    spot, strike, time_to_expiry, sigma = args[0], args[1], args[2], args[3]
    risk_free = args[4] if len(args) > 4 else 0.05
    if not isinstance(result, float):
        return False
    # THE RULE: the four non-positive guards return 0.0
    if time_to_expiry <= 0 or sigma <= 0 or spot <= 0 or strike <= 0:
        return result == 0.0
    d1 = (math.log(spot / strike) + (risk_free + 0.5 * sigma**2) * time_to_expiry) / (
        sigma * math.sqrt(time_to_expiry)
    )
    expected = float(norm.cdf(d1))
    return abs(result - expected) < 1e-12


def _ensures_pcr(args, kwargs, result) -> bool:
    calls = args[0]
    puts = args[1]
    min_volume = args[2] if len(args) > 2 else kwargs.get("min_volume", 100)
    call_vol = int(calls["volume"].fillna(0).sum()) if "volume" in calls.columns else 0
    put_vol = int(puts["volume"].fillna(0).sum()) if "volume" in puts.columns else 0
    # THE RULE: insufficient data is None
    if call_vol < min_volume and put_vol < min_volume:
        return result is None
    # THE RULE: a zero denominator is the documented 5.0 cap, not a division
    if call_vol == 0:
        return result == 5.0
    return result is not None and abs(result - round(put_vol / call_vol, 4)) < 1e-9


def _ensures_vrp(args, _kwargs, result) -> bool:
    iv30, realized = args[0], args[1]
    # THE RULE: a None or a near-zero input is None (never a fabricated 0.0)
    if iv30 is None or realized is None or iv30 < 0.001 or realized < 0.001:
        return result is None
    return result is not None and abs(result - round(iv30**2 - realized**2, 6)) < 1e-9


_BS_CASES = (
    (0.0, 100.0, 1.0, 0.2),
    (100.0, 0.0, 1.0, 0.2),
    (100.0, 100.0, 0.0, 0.2),
    (100.0, 100.0, 1.0, 0.0),
    (100.0, 100.0, 1.0, 0.2),
    (120.0, 100.0, 1.0, 0.2),
    (80.0, 100.0, 1.0, 0.2),
)
_PCR_CASES = (
    (pd.DataFrame({"volume": [1000, 500]}), pd.DataFrame({"volume": [500, 100]}), 100),
    (pd.DataFrame({"x": [1]}), pd.DataFrame({"x": [1]}), 100),
    (pd.DataFrame({"volume": [0]}), pd.DataFrame({"volume": [1000]}), 100),
    (pd.DataFrame({"volume": [10]}), pd.DataFrame({"volume": [10]}), 100),
)
_VRP_CASES = ((0.25, 0.20), (None, 0.2), (0.25, None), (0.0, 0.2), (0.25, 0.0), (0.30, 0.15))

BS_CONTRACT = Contract(
    name="_bs_delta_call", requires=None, ensures=_ensures_bs_delta, cases=_BS_CASES
)
PCR_CONTRACT = Contract(
    name="_compute_put_call_ratio", requires=None, ensures=_ensures_pcr, cases=_PCR_CASES
)
VRP_CONTRACT = Contract(
    name="_compute_variance_risk_premium",
    requires=None,
    ensures=_ensures_vrp,
    cases=_VRP_CASES,
)


def test_the_three_contracts_hold():
    assert BS_CONTRACT.check(_bs_delta_call) == len(_BS_CASES)
    assert PCR_CONTRACT.check(_compute_put_call_ratio) == len(_PCR_CASES)
    assert VRP_CONTRACT.check(_compute_variance_risk_premium) == len(_VRP_CASES)


def test_the_bs_delta_guards_and_its_monotonicity():
    for args in (
        (0.0, 100.0, 1.0, 0.2),
        (100.0, 0.0, 1.0, 0.2),
        (100.0, 100.0, 0.0, 0.2),
        (100.0, 100.0, 1.0, 0.0),
    ):
        assert _bs_delta_call(*args) == 0.0, args
    atm = _bs_delta_call(100.0, 100.0, 1.0, 0.2)
    itm = _bs_delta_call(120.0, 100.0, 1.0, 0.2)
    otm = _bs_delta_call(80.0, 100.0, 1.0, 0.2)
    assert abs(atm - 0.6368) < 1e-3, atm
    assert itm > atm > otm, (itm, atm, otm)


def test_the_put_call_ratio_and_its_insufficient_data_cases():
    calls = pd.DataFrame({"volume": [1000, 500]})
    puts = pd.DataFrame({"volume": [500, 100]})
    assert abs(_compute_put_call_ratio(calls, puts) - 0.4) < 1e-9
    assert _compute_put_call_ratio(pd.DataFrame({"x": [1]}), pd.DataFrame({"x": [1]})) is None
    assert (
        _compute_put_call_ratio(pd.DataFrame({"volume": [10]}), pd.DataFrame({"volume": [10]}))
        is None
    )


def test_a_zero_call_volume_returns_the_documented_five_cap():
    """The discriminating rule: cap at 5.0 for extreme bearish, never a division by zero."""
    got = _compute_put_call_ratio(pd.DataFrame({"volume": [0]}), pd.DataFrame({"volume": [1000]}))
    assert got == 5.0, got


def test_the_variance_risk_premium_is_iv_squared_minus_rv_squared():
    assert abs(_compute_variance_risk_premium(0.25, 0.20) - 0.0225) < 1e-9
    assert abs(_compute_variance_risk_premium(0.30, 0.15) - 0.0675) < 1e-9
    assert _compute_variance_risk_premium(None, 0.2) is None
    assert _compute_variance_risk_premium(0.25, None) is None
    assert _compute_variance_risk_premium(0.0, 0.2) is None
    assert _compute_variance_risk_premium(0.25, 0.0) is None


def test_the_contract_refuses_a_body_that_divides_by_zero_call_volume():
    def divides_unconditionally(calls_df, puts_df, min_volume: int = 100) -> float | None:
        """The pre-contract shortcut: `put_vol / call_vol` with no cap."""
        call_vol = int(calls_df["volume"].fillna(0).sum()) if "volume" in calls_df.columns else 0
        put_vol = int(puts_df["volume"].fillna(0).sum()) if "volume" in puts_df.columns else 0
        if call_vol < min_volume and put_vol < min_volume:
            return None
        return round(put_vol / call_vol, 4) if call_vol else float("inf")

    calls = pd.DataFrame({"volume": [0]})
    puts = pd.DataFrame({"volume": [1000]})
    try:
        PCR_CONTRACT.check(divides_unconditionally)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the uncapped division.
        pass
    else:
        raise AssertionError("the clause accepted an uncapped division by zero call volume")
    assert not _ensures_pcr((calls, puts), {}, divides_unconditionally(calls, puts)), (
        "the clause accepted inf where the docstring says cap at 5.0"
    )
