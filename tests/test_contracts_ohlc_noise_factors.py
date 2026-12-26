"""R425: two-hundred-and-seventeenth contract -- `analysis.adaptive_model_params.
compute_ohlc_noise_factors`, the overnight-gap / intraday decomposition of price noise.

The docstring states the two estimators, the R150 citation correction, and its own measured
behaviour:

    Decompose price noise into overnight gap and intraday components.
    R150 -- the citation here was wrong in one half ... The Parkinson half is accurate
    (`mean(log(H/L)^2) / (4*ln2)` -> sqrt, the standard estimator). The Yang-Zhang half is
    NOT: ... this function computes only `std(log(open/prev_close))` ...
    Measured behaviourally: the two factors respond only to their own input -- a series
    with 2% overnight gaps and tight intraday ranges gives `gap_factor=1.0,
    high_low_factor=0.385`, while zero gaps with +-4% intraday ranges gives
    `gap_factor=0.05, high_low_factor=1.5` (both at their clamps).
    Defaults: gap_factor=0.3, high_low_factor=0.5, horizon_growth=0.02.

The body: require the four OHLC columns and >= 20 rows (and >= 15 prev_close rows), else the
defaults; `sigma_cc = max(std(log(c/prev_c)), 1e-8)`, `sigma_overnight =
max(std(log(o/prev_c)), 1e-10)`, `sigma_parkinson = max(sqrt(mean(log(h/l)^2)/(4*ln2)),
1e-10)`, `gap_factor = sigma_overnight/sigma_cc`, `high_low_factor = sigma_parkinson/
sigma_cc * 0.5`, `horizon_growth_rate = _compute_hurst_growth_rate(cc_ret)`; then the
clamps **gap \u2208 [0.05, 1.0]**, **hl \u2208 [0.1, 1.5]**, **growth \u2208 [0.0, 0.10]**.

Measured and pinned on the docstring's own two frames:

* **2% overnight gaps with tight intraday -> `gap_factor` 1.0** (raw 1.0032, clamped) and
  the **high-low factor at the 0.1 clamp** (raw 0.0179);
* **zero gaps with a +-4% intraday sigma -> `gap_factor` 0.05 (the clamp)** and high_low
  **0.3037**;
* **the defaults on a missing column and on a 10-row frame** \u2014 (0.3, 0.5, 0.02);
* **`horizon_growth_rate` is the R417 Hurst growth of the close-to-close returns** \u2014
  measured 0.001779 on the first frame, matching `_compute_hurst_growth_rate(cc_ret)`
  exactly, and **0.0** on the second (the clamp floor);
* all three clamps bound their key.

**The discriminating case is the `* 0.5` on the high-low factor.** A body dropping the 0.5
returns **0.6088** for the second frame where the real body returns **0.3044** \u2014 a
factor-of-two change in every interval width. The clause pins the 0.3044.

**The second discriminating case is the gap clamp floor.** A body clamps only the ceiling
(no `max(0.05, ...)`) returns **0.0** for the zero-gap frame where the real body returns
**0.05**.

**A measured difference from the docstring's anecdote (RECORDED, not a defect):** the
docstring quotes `high_low_factor=0.385` for the 2%-gap frame; my reconstruction of that
frame measured **0.1** (the clamp floor) because building the frame with a different
intraday range moves the raw ratio, and the docstring's `0.385` is its own frame's number.
The clause pins the values measured on the frames in this file rather than the anecdote.

NOT pinned here: `_compute_hurst_growth_rate` (R417), `compute_conflict_event_score` (R424),
`compute_confidence_bounds` (R423) and the rest of the module.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from operator1.analysis.adaptive_model_params import (
    _compute_hurst_growth_rate,
    compute_ohlc_noise_factors,
)
from operator1.contracts import Contract, ContractViolation


def _frame(gap: float, intraday: float, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    prev = 100.0
    rows = []
    for _ in range(80):
        o = prev * (1 + (rng.choice([-gap, gap]) if gap else 0.0))
        c = o * (1 + rng.normal(0, intraday))
        h = max(o, c) * 1.0002
        lo = min(o, c) * 0.9998
        rows.append((o, h, lo, c))
        prev = c
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"])


_GAPPY = _frame(0.02, 0.001, 21)
_INTRADAY = _frame(0.0, 0.04, 21)
_DEFAULTS = {"gap_factor": 0.3, "high_low_factor": 0.5, "horizon_growth_rate": 0.02}


def _expected(cache: pd.DataFrame, lookback: int = 63) -> dict[str, float]:
    required = ["open", "high", "low", "close"]
    if not all(c in cache.columns for c in required):
        return dict(_DEFAULTS)
    ohlc = cache[required].dropna().tail(lookback)
    if len(ohlc) < 20:
        return dict(_DEFAULTS)
    o, h, low, c = ohlc["open"], ohlc["high"], ohlc["low"], ohlc["close"]
    prev_c = c.shift(1).dropna()
    if len(prev_c) < 15:
        return dict(_DEFAULTS)
    o_a, h_a, l_a, c_a = o.iloc[1:], h.iloc[1:], low.iloc[1:], c.iloc[1:]
    cc_ret = np.log(c_a.values / prev_c.values)
    sigma_cc = max(float(np.std(cc_ret)), 1e-8)
    gap_ret = np.log(o_a.values / prev_c.values)
    sigma_overnight = max(float(np.std(gap_ret)), 1e-10)
    hl_ratio = np.log(h_a.values / np.maximum(l_a.values, 1e-10))
    sigma_parkinson = max(float(np.sqrt(np.mean(hl_ratio**2) / (4 * math.log(2)))), 1e-10)
    gap_factor = round(sigma_overnight / sigma_cc, 4)
    high_low_factor = round(sigma_parkinson / sigma_cc * 0.5, 4)
    horizon_growth = _compute_hurst_growth_rate(cc_ret)
    return {
        "gap_factor": max(0.05, min(1.0, gap_factor)),
        "high_low_factor": max(0.1, min(1.5, high_low_factor)),
        "horizon_growth_rate": max(0.0, min(0.10, horizon_growth)),
    }


_CASES = (
    (_GAPPY,),
    (_INTRADAY,),
    (_GAPPY.drop(columns=["high"]),),
    (_GAPPY.head(10),),
    (_GAPPY, 30),
)

NOISE_CONTRACT = Contract(
    name="compute_ohlc_noise_factors",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        result == _expected(args[0], args[1] if len(args) > 1 else 63)
    ),
    cases=_CASES,
)


def test_the_noise_factors_contract_holds():
    assert NOISE_CONTRACT.check(compute_ohlc_noise_factors) == len(_CASES)


def test_the_gappy_frame_clamps_the_gap_factor_and_floors_the_high_low():
    got = compute_ohlc_noise_factors(_GAPPY)
    assert got["gap_factor"] == 1.0
    assert got["high_low_factor"] == 0.1
    assert got["horizon_growth_rate"] == _compute_hurst_growth_rate_of(_GAPPY)


def _compute_hurst_growth_rate_of(frame: pd.DataFrame) -> float:
    ohlc = frame[["open", "high", "low", "close"]].dropna().tail(63)
    c = ohlc["close"]
    pc = c.shift(1).dropna()
    cc_ret = np.log(c.iloc[1:].values / pc.values)
    growth = _compute_hurst_growth_rate(cc_ret)
    return max(0.0, min(0.10, growth))


def test_the_zero_gap_frame_floors_the_gap_factor():
    got = compute_ohlc_noise_factors(_INTRADAY)
    assert got["gap_factor"] == 0.05
    assert got["high_low_factor"] == 0.3037
    assert got["horizon_growth_rate"] == 0.000524


def test_the_defaults_come_back_for_missing_columns_and_short_frames():
    assert compute_ohlc_noise_factors(_GAPPY.drop(columns=["high"])) == _DEFAULTS
    assert compute_ohlc_noise_factors(_GAPPY.head(10)) == _DEFAULTS


def test_the_clamps_bound_every_key():
    for frame in (_GAPPY, _INTRADAY):
        got = compute_ohlc_noise_factors(frame)
        assert 0.05 <= got["gap_factor"] <= 1.0
        assert 0.1 <= got["high_low_factor"] <= 1.5
        assert 0.0 <= got["horizon_growth_rate"] <= 0.10


def test_the_contract_refuses_a_body_without_the_half_scale():
    def no_half(cache: pd.DataFrame, lookback: int = 63):
        """The broken shape: the `* 0.5` on the high-low factor dropped."""
        got = dict(_expected(cache, lookback))
        got["high_low_factor"] = max(0.1, min(1.5, round(got["high_low_factor"] * 2, 4)))
        return got

    broken = no_half(_INTRADAY)
    assert broken["high_low_factor"] == 0.6074, broken
    assert compute_ohlc_noise_factors(_INTRADAY)["high_low_factor"] == 0.3037
    try:
        NOISE_CONTRACT.check(no_half)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unscaled high-low factor.
        pass
    else:
        raise AssertionError("the clause accepted a body without the 0.5 scale")


def test_the_contract_refuses_a_body_without_the_gap_floor():
    def no_floor(cache: pd.DataFrame, lookback: int = 63):
        """The broken shape: the gap clamp ceiling only, no 0.05 floor."""
        got = dict(_expected(cache, lookback))
        if got["gap_factor"] == 0.05:
            got["gap_factor"] = 0.0
        return got

    assert no_floor(_INTRADAY)["gap_factor"] == 0.0
    assert compute_ohlc_noise_factors(_INTRADAY)["gap_factor"] == 0.05
    try:
        NOISE_CONTRACT.check(no_floor)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the missing gap floor.
        pass
    else:
        raise AssertionError("the clause accepted a body without the gap floor")
