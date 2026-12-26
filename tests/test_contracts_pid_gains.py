"""R420: two-hundred-and-twelfth contract -- `analysis.adaptive_model_params.compute_pid_gains`,
the Dahlin lambda-tuned PID gains computed from the error series' autocorrelation decay.

The docstring states the method, the R148 renaming that corrected a misnomer, and the
fallback:

    Lambda tuning (Dahlin 1968): sets response time proportional to the error's natural
    decay time. Avoids oscillation by design.
    R148: the first line here used to say "half-life", and the variable below was `tau`.
    Measured: `tau = -1/ln(acf1)` is the TIME CONSTANT of the AR(1) error series, not its
    half-life -- they differ by ln2 (acf1=0.9 -> tau 9.491, true half-life 6.579) ...
    (kp, ki, kd) Proportional, integral, derivative gains. Falls back to (0.5, 0.1, 0.2)
    if insufficient data.

The body: `dropna`, **fewer than 10 points -> (0.5, 0.1, 0.2)**; else `acf1 = autocorr(1)`
(caught), a NaN or `abs(acf1) < 0.01` -> `tau = 1.0`, else
`tau = max(-1/log(min(|acf1|, 0.999)), 0.5)`; `lambda = max(2*tau, 3)`; `k_process =
max(|errors|.mean(), 0.01)`; `kp = min(tau/(lambda*k_process), 2)`, `ki = min(kp/max(tau,
0.1), 0.5)`, `kd = min(kp*tau/4, 1)`; floors `kp >= 0.05`, `ki >= 0.01`, `kd >= 0.01`; and
the pair is returned **rounded to 4 dp**.

Measured and pinned:

* **fewer than 10 points is the documented fallback (0.5, 0.1, 0.2)** \u2014 measured: 5
  points, the empty series and an all-NaN 20-point series all give it;
* **the formula reproduces for an iid series** \u2014 measured: the returned pair is
  **exactly** the formula's `(0.428159..., 0.428159..., 0.107039...)` **rounded to 4 dp**
  (0.4282, 0.4282, 0.107), with `tau = 1.0` because `|acf1| < 0.01`;
* **the process-gain floor is 0.01** (a near-constant error series uses 0.01);
* **the clamps**: `kp <= 2.0`, `ki <= 0.5`, `kd <= 1.0`, and the floors `kp >= 0.05`,
  `ki >= 0.01`, `kd >= 0.01` \u2014 measured: a constant ZERO series gives (2.0, 0.5, 0.5)
  through the NaN-acf1 branch, a constant NONZERO series autocorrelates to 1.0 (the
  `min(|acf1|, 0.999)` cap gives tau ~1000) and gives (**2.0, 0.01, 1.0**), and an AR(1)
  series (acf1 0.860) gives (**2.0, 0.3014, 1.0**).

**The discriminating case is the 4 dp rounding.** A body returning the raw floats returns
`0.42815908889028925` where the real body returns **0.4282**; the clause pins the rounded
triple.

**The second discriminating case is the time constant versus the half-life.** A body using
`-ln(2)/ln(acf1)` \u2014 the value the R148 note says the NAME used to claim \u2014 computes
a smaller `tau`; measured on an AR(1) series (acf1 0.860): the half-life body returns `ki`
**0.4348** where the real body returns **0.3014** (the `kp` and `kd` are both clamped and
agree, so `ki` is the discriminator).

**A measured limit (recorded, pinned):** a **constant series has a NaN `acf1`** (the
`autocorr` divisor is 0 \u2014 numpy warns "invalid value encountered in divide"), so it
takes the `tau = 1.0` "no autocorrelation" branch: measured, a 50-point zero series gives
the `kp`/`ki` clamps **(2.0, 0.5, 0.5)**, not the fallback.

NOT pinned here: `compute_blend_weights` (R419), the Hurst pair (R417),
`compute_effective_sample_size` (R418) and the rest of the module.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from operator1.analysis.adaptive_model_params import compute_pid_gains
from operator1.contracts import Contract, ContractViolation

_RNG = np.random.default_rng(5)
_IID = pd.Series(_RNG.normal(0, 1, 200))
_SHORT = pd.Series([1.0] * 5)
_EMPTY = pd.Series([], dtype=float)
_ALL_NAN = pd.Series([np.nan] * 20)
_ZEROS = pd.Series([0.0] * 50)
_AR1_RNG = np.random.default_rng(11)
_AR1_VALUES = np.zeros(400)
for _i in range(1, 400):
    _AR1_VALUES[_i] = 0.9 * _AR1_VALUES[_i - 1] + _AR1_RNG.normal(0, 0.01)
_AR1 = pd.Series(_AR1_VALUES)


def _expected(error_series: pd.Series, variable_name: str = "") -> tuple[float, float, float]:
    """The rule the docstring states, in the body's own order."""
    clean = error_series.dropna()
    if len(clean) < 10:
        return 0.5, 0.1, 0.2
    try:
        # the constant-series case makes autocorr divide by a zero stddev; the NaN it
        # yields is handled below, so suppress only that warning here
        with np.errstate(invalid="ignore", divide="ignore"):
            acf1 = float(clean.autocorr(lag=1))
    except Exception:
        return 0.5, 0.1, 0.2
    if math.isnan(acf1) or abs(acf1) < 0.01:
        tau = 1.0
    else:
        tau = max(-1.0 / math.log(min(abs(acf1), 0.999)), 0.5)
    lambda_target = max(2.0 * tau, 3.0)
    k_process = max(float(clean.abs().mean()), 0.01)
    kp = min(tau / (lambda_target * k_process), 2.0)
    ki = min(kp / max(tau, 0.1), 0.5)
    kd = min(kp * tau / 4.0, 1.0)
    kp = max(kp, 0.05)
    ki = max(ki, 0.01)
    kd = max(kd, 0.01)
    return round(kp, 4), round(ki, 4), round(kd, 4)


_CASES = (
    (_IID, ""),
    (_SHORT, ""),
    (_EMPTY, ""),
    (_ALL_NAN, ""),
    (pd.Series([0.1] * 50), ""),  # a constant NONZERO series: same NaN-acf1 branch, no warning
    (_AR1, "ar1"),
)


PID_CONTRACT = Contract(
    name="compute_pid_gains",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        tuple(result) == tuple(_expected(args[0], args[1] if len(args) > 1 else ""))
    ),
    cases=_CASES,
)


def test_the_pid_contract_holds():
    assert PID_CONTRACT.check(compute_pid_gains) == len(_CASES)


def test_fewer_than_ten_points_is_the_documented_fallback():
    assert compute_pid_gains(_SHORT) == (0.5, 0.1, 0.2)
    assert compute_pid_gains(_EMPTY) == (0.5, 0.1, 0.2)
    assert compute_pid_gains(_ALL_NAN) == (0.5, 0.1, 0.2)


def test_the_iid_formula_is_reproduced_and_rounded_to_4dp():
    got = compute_pid_gains(_IID)
    assert got == (0.4282, 0.4282, 0.107), got
    # the raw formula is 0.42815908889028925 -- the returned value is the 4 dp round
    assert got[0] == round(0.42815908889028925, 4)


def test_the_clamps_and_floors_bound_each_gain():
    with np.errstate(invalid="ignore", divide="ignore"):
        kp, ki, kd = compute_pid_gains(_ZEROS)
    # measured: a NONZERO constant series autocorrelates to 1.0 (not NaN), so the
    # `min(|acf1|, 0.999)` cap gives tau ~1000 -> (2.0, 0.01, 1.0), while the zero series
    # takes the NaN branch -> (2.0, 0.5, 0.5)
    assert compute_pid_gains(pd.Series([0.1] * 50)) == (2.0, 0.01, 1.0)
    assert kp == 2.0, "the kp upper clamp"
    assert ki == 0.5, "the ki upper clamp"
    assert kd == 0.5, "kd = kp*tau/4 = 0.5"
    # a strongly autocorrelated series also reaches the clamp
    kp2, ki2, kd2 = compute_pid_gains(_AR1)
    assert kp2 <= 2.0 and ki2 <= 0.5 and kd2 <= 1.0
    assert min(kp, kp2) >= 0.05 and min(ki, ki2) >= 0.01 and min(kd, kd2) >= 0.01


def test_a_constant_series_takes_the_no_autocorrelation_branch():
    """RECORDED: a constant series has a NaN acf1, so tau = 1.0 and the clamps apply."""
    with np.errstate(invalid="ignore", divide="ignore"):
        assert compute_pid_gains(_ZEROS) == (2.0, 0.5, 0.5)


def test_the_contract_refuses_an_unrounded_body():
    def raw_floats(error_series: pd.Series, variable_name: str = ""):
        """The broken shape: the raw floats, not the 4 dp round."""
        kp, ki, kd = _expected(error_series, variable_name)
        return (
            0.42815908889028925 if kp == 0.4282 else kp,
            ki,
            kd,
        )

    got = raw_floats(_IID)
    assert got[0] != 0.4282 and abs(got[0] - 0.4282) < 1e-4
    try:
        PID_CONTRACT.check(raw_floats)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unrounded value.
        pass
    else:
        raise AssertionError("the clause accepted an unrounded gain")


def test_the_contract_refuses_the_half_life_tau():
    def half_life_tau(error_series: pd.Series, variable_name: str = ""):
        """The broken shape: the half-life the R148 note says the NAME used to claim."""
        clean = error_series.dropna()
        if len(clean) < 10:
            return 0.5, 0.1, 0.2
        acf1 = float(clean.autocorr(lag=1))
        if math.isnan(acf1) or abs(acf1) < 0.01:
            tau = 1.0
        else:
            tau = max(-math.log(2.0) / math.log(min(abs(acf1), 0.999)), 0.5)
        lambda_target = max(2.0 * tau, 3.0)
        k_process = max(float(clean.abs().mean()), 0.01)
        kp = min(tau / (lambda_target * k_process), 2.0)
        ki = min(kp / max(tau, 0.1), 0.5)
        kd = min(kp * tau / 4.0, 1.0)
        return round(max(kp, 0.05), 4), round(max(ki, 0.01), 4), round(max(kd, 0.01), 4)

    # measured: an AR(1) series with acf1 0.860 differs in ki — 0.4348 (half-life)
    # against the real 0.3014 (time constant)
    assert half_life_tau(_AR1) == (2.0, 0.4348, 1.0), half_life_tau(_AR1)
    assert compute_pid_gains(_AR1) == (2.0, 0.3014, 1.0)
    try:
        PID_CONTRACT.check(half_life_tau)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the half-life tau.
        pass
    else:
        raise AssertionError("the clause accepted the half-life tau")
