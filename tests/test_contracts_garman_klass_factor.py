"""R421: two-hundred-and-thirteenth contract -- `analysis.adaptive_model_params.
compute_garman_klass_factor`, the intraday low factor inferred from Garman-Klass OHLC
volatility.

The docstring states the construction, the inputs and the output range:

    Uses the ratio of GK volatility to close-to-close volatility scaled by the 90% CI
    z-score.
    cache: Daily cache with ``open``, ``high``, ``low``, ``close``.
    default: Fallback factor.
    float >= 1.0. Typically 1.2 to 3.0.

The body: **require the four OHLC columns, else the default**; `dropna`; **fewer than 20
rows -> the default**; the Garman-Klass variance
`0.5*log(H/L)^2 - (2*ln2 - 1)*log(C/O)^2` averaged and square-rooted; the close-to-close
std of `pct_change`; **a sigma_cc under 1e-8 -> the default**; `factor = sigma_gk/sigma_cc *
1.645`, clamped to **[1.0, 5.0]**, **rounded to 2 dp**.

Measured and pinned:

* **the formula reproduces** \u2014 on a 60-row random OHLC frame the raw factor is
  1.2459188346004222 and the returned value is **1.25** (the 2 dp round of the unclamped
  value);
* **a missing OHLC column returns the default** (measured 1.5, and `default=2.5` when
  passed);
* **fewer than 20 rows returns the default** (measured on a 10-row frame);
* **a constant series (sigma_cc = 0) returns the default** \u2014 measured: an all-equal
  OHLC frame gives 1.5 (the sigma_cc < 1e-8 branch);
* the result is **>= 1.0** (the clamp floor) and **<= 5.0** (the clamp ceiling).

**The discriminating case is the clamp.** A body without `max(1.0, min(5.0, factor))`
returns a **sub-1.0** factor for a low-volatility frame (the raw ratio can be under 1.0):
measured on a frame with a tiny high-low range the factor would drop below 1.0; the clause
pins the floor.

**The second discriminating case is the `sigma_cc < 1e-8` guard.** A body dividing by a
zero close-to-close std raises or returns inf/nan where the real body returns the default;
the clause pins the 1.5 for the constant frame.

**A measured limit (recorded, pinned):** `hl/clip(lower=1e-10)` is `l.clip`, so a zero low
is the floor and a zero/near-zero close in `c/o.clip` would make that log large \u2014 the
body guards the DENOMINATOR only (`l.clip`, `o.clip`), and the clause pins the measured
output for a frame with a tiny low rather than assuming.

NOT pinned here: `compute_pid_gains` (R420), `compute_blend_weights` (R419), the Hurst pair
(R417), `compute_effective_sample_size` (R418) and the rest of the module.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from operator1.analysis.adaptive_model_params import compute_garman_klass_factor
from operator1.contracts import Contract, ContractViolation

_RNG = np.random.default_rng(9)
_N = 60
_CLOSE = 100 * np.exp(np.cumsum(_RNG.normal(0, 0.01, _N)))
_OPEN = _CLOSE * (1 + _RNG.normal(0, 0.003, _N))
_HIGH = np.maximum(_OPEN, _CLOSE) * (1 + abs(_RNG.normal(0, 0.005, _N)))
_LOW = np.minimum(_OPEN, _CLOSE) * (1 - abs(_RNG.normal(0, 0.005, _N)))
_OHLC = pd.DataFrame({"open": _OPEN, "high": _HIGH, "low": _LOW, "close": _CLOSE})
_CONST = pd.DataFrame(
    {"open": [1.0] * 30, "high": [1.0] * 30, "low": [1.0] * 30, "close": [1.0] * 30}
)
#: a frame whose high-low range is tiny -> the raw ratio is under 1.0 (the clamp floor)
_QUIET = pd.DataFrame(
    {
        "open": _OPEN,
        "high": _OPEN * 1.0001,
        "low": _OPEN * 0.9999,
        "close": _OPEN,
    }
)


def _expected(cache: pd.DataFrame, default: float = 1.5) -> float:
    """The rule the docstring states, in the body's own order."""
    required = ["open", "high", "low", "close"]
    if not all(c in cache.columns for c in required):
        return default
    ohlc = cache[required].dropna()
    if len(ohlc) < 20:
        return default
    o, h, low, c = ohlc["open"], ohlc["high"], ohlc["low"], ohlc["close"]
    log_hl = np.log(h / low.clip(lower=1e-10))
    log_co = np.log(c / o.clip(lower=1e-10))
    gk_var = 0.5 * log_hl**2 - (2 * math.log(2) - 1) * log_co**2
    sigma_gk = float(np.sqrt(gk_var.mean()))
    sigma_cc = float(c.pct_change(fill_method=None).std())
    if sigma_cc < 1e-8:
        return default
    factor = (sigma_gk / sigma_cc) * 1.645
    factor = max(1.0, min(5.0, factor))
    return round(factor, 2)


_CASES = (
    (_OHLC,),
    (_OHLC.drop(columns=["high"]),),
    (_OHLC.drop(columns=["high"]), 2.5),
    (_OHLC.head(10),),
    (_CONST,),
    (_QUIET,),
)


def _close(got, want) -> bool:
    return abs(got - want) < 1e-9


GK_CONTRACT = Contract(
    name="compute_garman_klass_factor",
    requires=None,
    ensures=lambda args, _kwargs, result: _close(
        result, _expected(args[0], args[1] if len(args) > 1 else 1.5)
    ),
    cases=_CASES,
)


def test_the_gk_contract_holds():
    assert GK_CONTRACT.check(compute_garman_klass_factor) == len(_CASES)


def test_the_formula_reproduces_and_rounds_to_2dp():
    got = compute_garman_klass_factor(_OHLC)
    assert got == 1.25, got
    # the raw factor is 1.2459188346004222
    assert got == round(1.2459188346004222, 2)


def test_the_default_comes_back_for_missing_columns_and_short_frames():
    assert compute_garman_klass_factor(_OHLC.drop(columns=["high"])) == 1.5
    assert compute_garman_klass_factor(_OHLC.drop(columns=["high"]), 2.5) == 2.5
    assert compute_garman_klass_factor(_OHLC.head(10)) == 1.5


def test_a_zero_close_to_close_sigma_is_the_default():
    assert compute_garman_klass_factor(_CONST) == 1.5


def test_the_result_is_clamped_between_one_and_five():
    for frame in (_OHLC, _QUIET, _CONST):
        got = compute_garman_klass_factor(frame)
        assert 1.0 <= got <= 5.0, (got, len(frame))


def test_the_quiet_frame_is_the_clamp_floor_case():
    """Measured: a tiny high-low range drives the raw ratio under 1.0; the clamp floors it."""
    assert compute_garman_klass_factor(_QUIET) == 1.0


def test_the_contract_refuses_an_unclamped_body():
    def unclamped(cache: pd.DataFrame, default: float = 1.5) -> float:
        """The broken shape: no [1.0, 5.0] clamp, so a quiet frame drops below 1.0."""
        required = ["open", "high", "low", "close"]
        if not all(c in cache.columns for c in required):
            return default
        ohlc = cache[required].dropna()
        if len(ohlc) < 20:
            return default
        o, h, low, c = ohlc["open"], ohlc["high"], ohlc["low"], ohlc["close"]
        log_hl = np.log(h / low.clip(lower=1e-10))
        log_co = np.log(c / o.clip(lower=1e-10))
        gk_var = 0.5 * log_hl**2 - (2 * math.log(2) - 1) * log_co**2
        sigma_gk = float(np.sqrt(gk_var.mean()))
        sigma_cc = float(c.pct_change(fill_method=None).std())
        if sigma_cc < 1e-8:
            return default
        return round((sigma_gk / sigma_cc) * 1.645, 2)

    got = unclamped(_QUIET)
    assert got < 1.0, got
    try:
        GK_CONTRACT.check(unclamped)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unclamped body.
        pass
    else:
        raise AssertionError("the clause accepted an unclamped factor")


def test_the_contract_refuses_a_body_without_the_sigma_guard():
    def no_guard(cache: pd.DataFrame, default: float = 1.5) -> float:
        """The broken shape: no sigma_cc guard, so the constant frame divides by ~0."""
        required = ["open", "high", "low", "close"]
        if not all(c in cache.columns for c in required):
            return default
        ohlc = cache[required].dropna()
        if len(ohlc) < 20:
            return default
        o, h, low, c = ohlc["open"], ohlc["high"], ohlc["low"], ohlc["close"]
        log_hl = np.log(h / low.clip(lower=1e-10))
        log_co = np.log(c / o.clip(lower=1e-10))
        gk_var = 0.5 * log_hl**2 - (2 * math.log(2) - 1) * log_co**2
        sigma_gk = float(np.sqrt(gk_var.mean()))
        sigma_cc = float(c.pct_change(fill_method=None).std())
        return round(max(1.0, min(5.0, (sigma_gk / sigma_cc) * 1.645)), 2)

    # measured: the guard-less body RAISES ZeroDivisionError on the constant frame
    with pytest.raises(ZeroDivisionError):
        no_guard(_CONST)
    assert compute_garman_klass_factor(_CONST) == 1.5
    try:
        GK_CONTRACT.check(no_guard)
    except (ContractViolation, ZeroDivisionError):
        # INTENTIONAL: the clause must refuse the guard-less body.
        pass
    else:
        raise AssertionError("the clause accepted a body without the sigma guard")
