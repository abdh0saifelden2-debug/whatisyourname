"""R366: hundred-and-thirty-first contract -- `advanced_methods.compute_ou_mean_reversion`,
the Ornstein-Uhlenbeck fit and the three-way branch it publishes.

The docstring states the model and the formula:

    dX = theta*(mu - X)*dt + sigma*dW
    Half-life = ln(2) / theta

and the body states the direction test: "b should be negative for mean-reversion".

Measured and pinned:

* **fewer than 60 closes -> `{"available": False}`**, as do `None` and a frame without
  `close`;
* a **mean-reverting series** (a random walk clipped around 100) gives
  `available: True, theta > 0, mean_reverting: True` with **`half_life_days ==
  ln(2) / theta`** exactly (measured theta 0.004667 -> **148.5 days**), `mu` near the
  series mean (99.01) and a finite `current_deviation_pct`;
* a **trending series** gives the documented non-reverting branch: **`theta: 0.0`,
  `half_life_days: inf`, `mean_reverting: False`** and no `mu`/`sigma` keys;
* the **half-life is infinite exactly when the regression slope `b >= 0`** -- the branch
  the docstring names.

**The discriminating case is that branch.** A body that reported `mean_reverting: True`
regardless of the slope still returns a dict with numeric `theta` and would call a
**trending stock mean-reverting**, with a finite half-life computed from a positive `b`.
The clause pins the theta-0/inf/False branch.

NOT pinned here: the Piotroski F-score, the Altman Z'' double prime, the GARCH term
structure and the other twenty methods.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.hedge_fund.advanced_methods import compute_ou_mean_reversion

_INDEX = pd.date_range("2020-01-01", periods=300, freq="D")
_RNG = np.random.default_rng(0)
_MEAN_REVERTING = pd.DataFrame(
    {"close": np.clip(100 + np.cumsum(_RNG.normal(0, 1, 300)) * 0.1, 50, 150)}, index=_INDEX
)
_TRENDING = pd.DataFrame({"close": np.linspace(100.0, 300.0, 300)}, index=_INDEX)


def _ensures_ou(args, kwargs, result) -> bool:
    cache = args[0]
    lookback = args[1] if len(args) > 1 else kwargs.get("lookback", 252)
    if not isinstance(result, dict):
        return False
    # THE RULE: missing/short data answers `{"available": False}`
    if cache is None or "close" not in cache.columns:
        return result.get("available") is False
    closes = cache["close"].dropna()
    if len(closes) < 60:
        return result.get("available") is False
    recent = closes.iloc[-lookback:] if len(closes) >= lookback else closes
    x = recent.values
    dx = np.diff(x)
    design = np.column_stack([np.ones(len(x) - 1), x[:-1]])
    slope = float(np.linalg.lstsq(design, dx, rcond=None)[0][1])
    if slope >= 0:
        # THE RULE: a non-negative slope is NOT mean-reverting
        return (
            result.get("theta") == 0.0
            and result.get("half_life_days") == float("inf")
            and result.get("mean_reverting") is False
        )
    theta = -slope
    # THE RULE: half-life is ln(2) / theta, rounded to 1 place
    return (
        result.get("mean_reverting") is True
        and abs(result.get("theta", 0) - round(theta, 6)) < 1e-6
        and abs(result.get("half_life_days", 0) - round(math.log(2) / theta, 1)) < 1e-6
    )


_CASES = (
    (_MEAN_REVERTING,),
    (_TRENDING,),
    (None,),
    (pd.DataFrame({"x": [1.0] * 100}),),
    (pd.DataFrame({"close": [1.0] * 30}, index=_INDEX[:30]),),
)

OU_CONTRACT = Contract(
    name="compute_ou_mean_reversion", requires=None, ensures=_ensures_ou, cases=_CASES
)


def test_the_ou_contract_holds():
    assert OU_CONTRACT.check(compute_ou_mean_reversion) == len(_CASES)


def test_missing_or_short_data_is_unavailable():
    assert compute_ou_mean_reversion(None) == {"available": False}
    assert compute_ou_mean_reversion(pd.DataFrame({"x": [1.0] * 100})) == {"available": False}
    short = pd.DataFrame({"close": [1.0] * 30}, index=_INDEX[:30])
    assert compute_ou_mean_reversion(short) == {"available": False}


def test_a_mean_reverting_series_gets_a_finite_half_life_matching_the_formula():
    got = compute_ou_mean_reversion(_MEAN_REVERTING)
    assert got["available"] is True
    assert got["mean_reverting"] is True
    assert got["theta"] > 0
    assert abs(got["half_life_days"] - round(math.log(2) / got["theta"], 1)) < 1e-6
    assert abs(got["half_life_days"] - 148.5) < 1.0, got["half_life_days"]
    assert 90 < got["mu"] < 110
    assert "current_deviation_pct" in got


def test_the_trending_branch_is_theta_zero_infinite_half_life_not_reverting():
    """The discriminating rule: `b >= 0` is the documented non-reverting branch."""
    got = compute_ou_mean_reversion(_TRENDING)
    assert got["available"] is True
    assert got["theta"] == 0.0
    assert got["half_life_days"] == float("inf")
    assert got["mean_reverting"] is False
    assert "mu" not in got and "sigma" not in got


def test_the_contract_refuses_a_body_that_always_claims_mean_reversion():
    def always_reverting(cache: pd.DataFrame | None, lookback: int = 252) -> dict:
        """The pre-contract shortcut: the trend branch reports mean_reverting True."""
        out = dict(compute_ou_mean_reversion(cache, lookback))
        if out.get("available"):
            out["mean_reverting"] = True
            if out.get("theta") == 0.0:
                out["theta"] = 0.001
                out["half_life_days"] = round(math.log(2) / 0.001, 1)
        return out

    try:
        OU_CONTRACT.check(always_reverting)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the always-reverting body.
        pass
    else:
        raise AssertionError("the clause accepted a body that calls a trend mean-reverting")
    assert always_reverting(_TRENDING)["mean_reverting"] is True
    assert not _ensures_ou((_TRENDING,), {}, always_reverting(_TRENDING)), (
        "the clause accepted mean_reverting True for a trending series"
    )
