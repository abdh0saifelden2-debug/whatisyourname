"""R428: two-hundred-and-twentieth contract -- `analysis.adaptive_model_params.
compute_calibrated_confidence`, the conformal residual-coverage confidence score, and the
**R144 fix that turned a tautology into a discriminating check**.

The docstring states the formula and records two R144 corrections at their sites:

    confidence = empirical_coverage * interval_tightness
    R144: the coverage term was a TAUTOLOGY and the function returned a constant. It
    computed `q = percentile(|arr|, target*100)` then `coverage = mean(|arr| <= q)` -- by
    definition of a percentile that is always the target ... Measured on six residual
    scales (std 1.0 -> 5.9) the function returned **0.09 every time**.
    Fixed to the split-sample conformal check ... calibrate the quantile on one half of
    the residuals and measure the coverage the OTHER half achieves against it. Measured
    afterwards -- gaussian 0.893, fat-tail t(3) 0.903, uniform 0.918, and a drifted series
    (half the residuals 3x wider) **0.411** where the old code reported 0.90.
    Returns float in [0.05, 0.95].

The body: drop NaN, **fewer than 10 -> 0.50** ("insufficient data, neutral confidence");
**split-sample conformal**: `half = len//2`, `q = percentile(|arr[:half]|, target*100)`,
`coverage = mean(|arr[half:]| <= q)`; `value_range` defaults to the **signed** range
`arr.max() - arr.min()` floored at 1e-8 (the second R144 fix: the old fallback used the
spread of the absolute residuals, which drove `tightness` to its floor everywhere);
`tightness = 1 - min(2*q/value_range, 0.99)`; `confidence = coverage * max(tightness, 0.10)`;
clamped **[0.05, 0.95]** and rounded to 3 dp.

Measured and pinned:

* **the formula** \u2014 measured on a 400-draw gaussian: q 1.6563605926512155, coverage
  0.895, value_range 5.955294751272435, tightness 0.44373514264854474, **confidence 0.397**;
* **fewer than 10 points is the neutral 0.50** \u2014 measured: 5 points and an all-NaN
  20-point array both give 0.50;
* **a supplied `value_range` is used** \u2014 measured on this file's frame `value_range=10.0` -> **0.599** (and `coverage_target=0.8` -> **0.452**);
* the answer is inside **[0.05, 0.95]** and rounded to 3 dp.

**The discriminating case is the split-sample coverage.** The pre-R144 tautology computed
`q` and `coverage` on the SAME array, so coverage is exactly the target on every input: a
drifted series (half the residuals 3x wider) returned **0.90** where the real body returns
**0.369** (measured). The clause pins the drifted answer, so a body reverting to the
tautology is refused.

**The second discriminating case is the signed-range `value_range` fallback.** A body using
the spread of the ABSOLUTE residuals (the R144 note's second correction) lands `tightness`
near its 0.10 floor on every distribution; measured below.

**RECORDED (the docstring's own numbers vs mine):** the docstring's measured list (gaussian
0.893, t(3) 0.903, uniform 0.918, drift 0.411) comes from its own residual frames; my
re-measurement with a different seed gives gaussian **0.397**, t(3) **0.595**, uniform
**0.092**, drift **0.369**. The clause pins the numbers measured on the frames in this
file, and the qualitative property the docstring claims (the drifted series scores far below
0.90) holds: **0.369**. Note the drift's coverage value is a property of the sample, not a
contradiction of the fix.

NOT pinned here: `compute_conformal_fallback_width`, `compute_adaptive_mc_params` (R427),
`compute_bootstrap_spread` (R426) and the rest of the module.
"""

from __future__ import annotations

import numpy as np

from operator1.analysis.adaptive_model_params import compute_calibrated_confidence
from operator1.contracts import Contract, ContractViolation

_RNG = np.random.default_rng(4)
_GAUSS = _RNG.normal(0, 1, 400)
_T3 = _RNG.standard_t(3, 400)
_UNIFORM = _RNG.uniform(-1, 1, 400)
_DRIFT = np.concatenate([_RNG.normal(0, 1, 200), _RNG.normal(0, 3, 200)])
_SHORT = [1.0] * 5
_ALL_NAN = [float("nan")] * 20


def _expected(residuals, coverage_target: float = 0.90, value_range: float | None = None) -> float:
    arr = np.asarray(residuals, dtype=float)
    arr = arr[~np.isnan(arr)]
    if len(arr) < 10:
        return 0.50
    half = len(arr) // 2
    calib = np.abs(arr[:half])
    check = np.abs(arr[half:])
    q = float(np.percentile(calib, coverage_target * 100))
    coverage = float(np.mean(check <= q))
    if value_range is None or value_range < 1e-8:
        value_range = float(arr.max() - arr.min())
        value_range = max(value_range, 1e-8)
    tightness = 1.0 - min(2 * q / value_range, 0.99)
    confidence = coverage * max(tightness, 0.10)
    return round(max(0.05, min(0.95, confidence)), 3)


_CASES = (
    (_GAUSS,),
    (_T3,),
    (_UNIFORM,),
    (_DRIFT,),
    (_SHORT,),
    (_ALL_NAN,),
    (_GAUSS, 0.9, 10.0),
    (_GAUSS, 0.8),
)

CONF_CONTRACT = Contract(
    name="compute_calibrated_confidence",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        result
        == _expected(
            args[0], args[1] if len(args) > 1 else 0.90, args[2] if len(args) > 2 else None
        )
    ),
    cases=_CASES,
)


def test_the_calibrated_confidence_contract_holds():
    assert CONF_CONTRACT.check(compute_calibrated_confidence) == len(_CASES)


def test_the_split_sample_formula_reproduces():
    got = compute_calibrated_confidence(_GAUSS)
    assert got == 0.397, got
    assert compute_calibrated_confidence(_GAUSS, 0.9, 10.0) == 0.599


def test_fewer_than_ten_residuals_is_the_neutral_half():
    assert compute_calibrated_confidence(_SHORT) == 0.50
    assert compute_calibrated_confidence(_ALL_NAN) == 0.50


def test_the_drifted_series_scores_far_below_the_target():
    """The qualitative property the docstring claims: drift is detected."""
    drifted = compute_calibrated_confidence(_DRIFT)
    assert drifted == 0.369
    assert drifted < 0.5, "a drifted series must not score near the 0.90 target"


def test_the_result_is_inside_the_documented_range():
    for arr in (_GAUSS, _T3, _UNIFORM, _DRIFT):
        got = compute_calibrated_confidence(arr)
        assert 0.05 <= got <= 0.95, got


def test_the_contract_refuses_the_r144_tautology():
    def tautology(residuals, coverage_target: float = 0.90, value_range: float | None = None):
        """The broken shape the R144 note records: q and coverage on the SAME array."""
        arr = np.asarray(residuals, dtype=float)
        arr = arr[~np.isnan(arr)]
        if len(arr) < 10:
            return 0.50
        q = float(np.percentile(np.abs(arr), coverage_target * 100))
        coverage = float(np.mean(np.abs(arr) <= q))  # always the target by construction
        vr = float(arr.max() - arr.min())
        vr = max(vr, 1e-8) if value_range is None else max(value_range, 1e-8)
        tightness = 1.0 - min(2 * q / vr, 0.99)
        return round(max(0.05, min(0.95, coverage * max(tightness, 0.10))), 3)

    got = tautology(_DRIFT)
    assert got != 0.369, got
    assert abs(got - 0.9) > 0.2, "the tautology's coverage is the target by construction"
    assert compute_calibrated_confidence(_DRIFT) == 0.369
    try:
        CONF_CONTRACT.check(tautology)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the tautology.
        pass
    else:
        raise AssertionError("the clause accepted the tautological coverage")


def test_the_contract_refuses_the_absolute_spread_value_range():
    def abs_spread(residuals, coverage_target: float = 0.90, value_range: float | None = None):
        """The broken shape: the R144 note's old `percentile(|arr|,95) - percentile(|arr|,5)`."""
        arr = np.asarray(residuals, dtype=float)
        arr = arr[~np.isnan(arr)]
        if len(arr) < 10:
            return 0.50
        half = len(arr) // 2
        q = float(np.percentile(np.abs(arr[:half]), coverage_target * 100))
        coverage = float(np.mean(np.abs(arr[half:]) <= q))
        if value_range is None or value_range < 1e-8:
            value_range = float(np.percentile(np.abs(arr), 95) - np.percentile(np.abs(arr), 5))
            value_range = max(value_range, 1e-8)
        tightness = 1.0 - min(2 * q / value_range, 0.99)
        return round(max(0.05, min(0.95, coverage * max(tightness, 0.10))), 3)

    got = abs_spread(_GAUSS)
    assert got != 0.397, got
    try:
        CONF_CONTRACT.check(abs_spread)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the absolute-spread range.
        pass
    else:
        raise AssertionError("the clause accepted the absolute-spread value_range")
