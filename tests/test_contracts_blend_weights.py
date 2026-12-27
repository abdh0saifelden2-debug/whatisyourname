"""R419: two-hundred-and-eleventh contract -- `analysis.adaptive_model_params.compute_blend_weights`,
the inverse-variance blend between the sigmoid and Cox survival models.

The docstring states the method, the config override and both fallbacks:

    Uses rolling prediction variance against actual survival mode flags
    (Cochrane 1954 inverse-variance combination).
    When ``scoring_weights.yml`` has ``survival_blend.use_adaptive: false``, this function
    returns the manual weights from config without computing the inverse-variance blend.
    Returns (w_sig, w_cox) -- Weights summing to 1.0. Falls back to (0.4, 0.6) if
    insufficient data.

The body: if the adaptive toggle is off, the configured weights; **fewer than `lookback`
rows in either series -> (0.4, 0.6)**; else the rolling variance of each error series, a
**both-under-1e-10 -> (0.5, 0.5)** guard, and `inv_sig / (inv_sig + inv_cox)` with
`inv = 1 / max(var, 1e-10)`.

Measured and pinned:

* **the inverse-variance formula** \u2014 measured on a 200-row random frame the returned
  pair is exactly `(inv_sig/(inv_sig+inv_cox), inv_cox/(inv_sig+inv_cox))` computed from
  `(sig-actual).tail(lookback).var()` and the same for cox (0.47520275425938846, "
  "0.5247972457406115);
* **the weights sum to 1.0** (measured);
* **fewer rows than `lookback` is the documented fallback (0.4, 0.6)** \u2014 measured: 50
  rows against the default lookback of 126;
* **both variances under 1e-10 is (0.5, 0.5)** \u2014 measured on a constant-error series;
* **one zero RESIDUAL variance does not blow up** \u2014 measured: a sigmoid EQUAL to the
  actual flags (residual variance exactly 0) with a varying Cox gives
  (0.9999999995984944, 4.0150574706894075e-10) through the `max(var, 1e-10)` floor, where a
  bare `1/var` **raises ZeroDivisionError** (measured);
* a CONSTANT sigmoid is not a zero-variance case (its residual variance is nonzero \u2014
  measured 0.4986483200024257, 0.5013516799975742), which is why the zero-residual frame is
  the one in the case table;
* **NaN actual flags fill to 0** and still produce a valid pair (measured).

**The discriminating case is the inverse-variance direction.** A body that returned
`(sig_var/(sig_var+cox_var), ...)` \u2014 the *variance*-weighted (not inverse) form \u2014
returns the swapped pair (the noisier model weighted higher): 0.4752 vs 0.5248 would flip.
The clause pins the measured pair, so the direction is fixed.

**The second discriminating case is the variance floor.** A body using bare `1.0/sig_var`
raises ZeroDivisionError or returns inf for the constant series where the real body falls
back to (0.5, 0.5); the clause pins that pair.

**RECORDED DIVERGENCE (no edit):** the config override path (`use_adaptive` off) reads
`sigmoid_weight`/`cox_weight` from `scoring_weights` and can return a pair that does NOT
sum to 1.0 (it returns whatever the config says). The docstring's "summing to 1.0" is the
computed branch's property; the clause pins only the computed branch and the two fallbacks,
and the config path is left as configured. Measured: with the default config the computed
branch runs.

NOT pinned here: `compute_pid_gains`, the Hurst pair (R417),
`compute_effective_sample_size` (R418) and the rest of the module.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.analysis.adaptive_model_params import compute_blend_weights
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.bdate_range("2024-01-01", periods=200)
_RNG = np.random.default_rng(3)
_ACTUAL = pd.Series(_RNG.integers(0, 2, 200).astype(float), index=_INDEX)
_SIG = pd.Series(_RNG.normal(0.5, 0.10, 200), index=_INDEX)
_COX = pd.Series(_RNG.normal(0.5, 0.05, 200), index=_INDEX)
_CONST = pd.Series([0.5] * 200, index=_INDEX)
_NAN_ACTUAL = pd.Series([np.nan] * 200, index=_INDEX)
#: a series that equals the actual flags -> ZERO residual variance (the variance floor case)
_ZERO_RESID = _ACTUAL.copy()


def _expected(sig, cox, actual_flags, lookback: int = 126) -> tuple[float, float]:
    """The rule the docstring states, in the body's own order."""
    if len(sig) < lookback or len(cox) < lookback:
        return 0.4, 0.6
    actual = actual_flags.fillna(0).astype(float)
    sig_var = float((sig - actual).tail(lookback).var())
    cox_var = float((cox - actual).tail(lookback).var())
    if sig_var < 1e-10 and cox_var < 1e-10:
        return 0.5, 0.5
    inv_sig = 1.0 / max(sig_var, 1e-10)
    inv_cox = 1.0 / max(cox_var, 1e-10)
    total = inv_sig + inv_cox
    return float(inv_sig / total), float(inv_cox / total)


_CASES = (
    (_SIG, _COX, _ACTUAL),
    (_SIG[:50], _COX[:50], _ACTUAL[:50]),
    (_CONST, _CONST, _ACTUAL),
    (_CONST, _COX, _ACTUAL),
    (_ZERO_RESID, _COX, _ACTUAL),
    (_ZERO_RESID, _ZERO_RESID, _ACTUAL),
    (_SIG, _COX, _NAN_ACTUAL),
    (_SIG, _COX, _ACTUAL, 60),
)


BLEND_CONTRACT = Contract(
    name="compute_blend_weights",
    requires=None,
    ensures=lambda args, _kwargs, result: tuple(result) == tuple(_expected(*args)),
    cases=_CASES,
)


def test_the_blend_contract_holds():
    assert BLEND_CONTRACT.check(compute_blend_weights) == len(_CASES)


def test_the_formula_is_inverse_variance_and_sums_to_one():
    w_sig, w_cox = compute_blend_weights(_SIG, _COX, _ACTUAL)
    assert abs(w_sig - 0.47520275425938846) < 1e-12
    assert abs(w_cox - 0.5247972457406115) < 1e-12
    assert abs(w_sig + w_cox - 1.0) < 1e-12


def test_fewer_rows_than_lookback_is_the_documented_fallback():
    assert compute_blend_weights(_SIG[:50], _COX[:50], _ACTUAL[:50]) == (0.4, 0.6)
    assert compute_blend_weights(_SIG[:50], _COX, _ACTUAL) == (0.4, 0.6)
    # the lookback is honoured both ways
    assert compute_blend_weights(_SIG, _COX, _ACTUAL, 60) != (0.4, 0.6)


def test_both_zero_variance_is_the_half_half_guard():
    assert compute_blend_weights(_CONST, _CONST, _ACTUAL) == (0.5, 0.5)


def test_one_zero_variance_stays_finite_through_the_floor():
    w = compute_blend_weights(_CONST, _COX, _ACTUAL)
    assert abs(w[0] - 0.4986483200024257) < 1e-12
    assert abs(w[1] - 0.5013516799975742) < 1e-12
    assert all(np.isfinite(v) for v in w)


def test_nan_flags_fill_to_zero_and_still_blend():
    w = compute_blend_weights(_SIG, _COX, _NAN_ACTUAL)
    assert abs(sum(w) - 1.0) < 1e-12


def test_the_contract_refuses_a_variance_signed_swap():
    def swapped(sig_series, cox_series, actual_flags, lookback: int = 126):
        """The broken shape: variance-weighted (not inverse), so the pair is flipped."""
        if len(sig_series) < lookback or len(cox_series) < lookback:
            return 0.4, 0.6
        actual = actual_flags.fillna(0).astype(float)
        sig_var = float((sig_series - actual).tail(lookback).var())
        cox_var = float((cox_series - actual).tail(lookback).var())
        if sig_var < 1e-10 and cox_var < 1e-10:
            return 0.5, 0.5
        total = sig_var + cox_var
        return float(sig_var / total), float(cox_var / total)

    got = swapped(_SIG, _COX, _ACTUAL)
    assert abs(got[0] - 0.47520275425938846) > 1e-6, "the real body returns the inverse form"
    try:
        BLEND_CONTRACT.check(swapped)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the variance-weighted body.
        pass
    else:
        raise AssertionError("the clause accepted the variance-weighted form")


def test_the_contract_refuses_a_body_without_the_variance_floor():
    """Measured: a zero-RESIDUAL series (sig == actual) has var 0, so a floor-less
    `1.0/sig_var` raises ZeroDivisionError where the real body returns a finite pair."""

    def no_floor(sig_series, cox_series, actual_flags, lookback: int = 126):
        """The broken shape: bare 1/var, no max(var, 1e-10)."""
        if len(sig_series) < lookback or len(cox_series) < lookback:
            return 0.4, 0.6
        actual = actual_flags.fillna(0).astype(float)
        sig_var = float((sig_series - actual).tail(lookback).var())
        cox_var = float((cox_series - actual).tail(lookback).var())
        if sig_var < 1e-10 and cox_var < 1e-10:
            return 0.5, 0.5
        inv_sig = 1.0 / sig_var  # no max(, 1e-10)
        inv_cox = 1.0 / cox_var
        total = inv_sig + inv_cox
        return float(inv_sig / total), float(inv_cox / total)

    with pytest.raises(ZeroDivisionError):
        no_floor(_ZERO_RESID, _COX, _ACTUAL)
    real = compute_blend_weights(_ZERO_RESID, _COX, _ACTUAL)
    assert abs(real[0] - 0.9999999995984944) < 1e-9
    assert abs(real[1] - 4.0150574706894075e-10) < 1e-15
    try:
        BLEND_CONTRACT.check(no_floor)
    except (ContractViolation, ZeroDivisionError):
        # INTENTIONAL: the clause must refuse the floor-less body.
        pass
    else:
        raise AssertionError("the clause accepted a body without the variance floor")
