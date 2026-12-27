"""R429: two-hundred-and-twenty-first contract -- `analysis.adaptive_model_params.
compute_conformal_fallback_width`, the IQR-scaled conformal prediction interval
half-width with a percentage-of-forecast fallback.

The docstring states the formula:

    Uses IQR of residuals scaled to desired coverage (Hyndman 2021).
    Falls back to 10% of forecast value when no residuals available.

The body: drop NaN; **fewer than 10 residuals -> the 10% fallback**; the IQR is
taken on the **SIGNED** residuals (`iqr/1.349 * z` -- the R144 note: on |arr| the
IQR is 0.831 so the division gives 0.62 sigma instead of 1.0, 38% too small); the
z-map is `{0.90: 1.645, 0.95: 1.96, 0.99: 2.576}` with **any unknown coverage
falling back to 1.645** (so 0.80 gives the same width as 0.90); the width is
floored at `abs(point_forecast) * 0.001` (the max keeps tiny IQR widths from
collapsing to zero when a forecast exists); the result is rounded to 6 dp; and a
missing/short residuals array returns `round(abs(point_forecast) * 0.10, 6)`.

Measured and pinned (frame: default_rng(7) on 300 gaussian residuals):

* gaussian -> **1.450532**; coverage 0.95 -> **1.728294** and 0.99 ->
  **2.271472** (ratio w95/w90 = 1.1914897 vs 1.96/1.645 = 1.1914894);
* **unknown coverages fall back to 1.645**: 0.80 and 0.926 both give the SAME
  width as 0.90 -> **1.450532**;
* **the forecast floor bites only past the IQR width**: point_forecast=5000.0 ->
  **5.0** (max(1.450532, 5.0)); on the narrower t(3)-like frame
  point_forecast=10000.0 -> **10.0**; a constant 20-point series (IQR 0.0) ->
  **0.0** with no forecast and **0.1** with point_forecast=100.0;
* **NaN residuals are dropped**: a 26-element mixed list (10 NaN) leaves 16,
  still >= 10 -> **1.688388** (without the drop numpy would produce NaN);
* **fewer than 10 and None fall back**: [1.0]*5 with pf=100 -> **10.0**
  (= 100 * 0.10); residuals=None pf=100 -> **10.0**; residuals=None pf=-25 ->
  **2.5** (abs sign); a negative forecast never changes the width -> -100.0
  still gives **1.450532**.

**Four discriminating cases pin the R144 shape.** Each mutant below differs from
the real body on 1-9 of the 16 probed cases (fixed z: G95/G99/G95pf;
no floor: Gpf5k/Tpf10k/CONSTpf100; NaN kept: MIXED; IQR-on-abs: nine cases).

NOT pinned here: `compute_adaptive_contagion_prob`, `compute_adaptive_
participation_rate`, `compute_regime_risk_multiplier` and the rest of the module.
"""

from __future__ import annotations

import numpy as np

from operator1.analysis.adaptive_model_params import compute_conformal_fallback_width
from operator1.contracts import Contract, ContractViolation

_RNG = np.random.default_rng(7)
_GAUSS = _RNG.normal(0, 1, 300)
_TIGHT = _RNG.normal(0, 0.5, 300)
_MIXED = list(_RNG.normal(0, 1, 16)) + [float("nan")] * 10
_SHORT = [1.0] * 5
_CONST = [1.0] * 20


def _expected(residuals, point_forecast: float = 0.0, coverage: float = 0.90) -> float:
    if residuals is not None:
        arr = np.asarray(residuals, dtype=float)
        arr = arr[~np.isnan(arr)]
        if len(arr) >= 10:
            iqr = float(np.percentile(arr, 75) - np.percentile(arr, 25))
            z = {0.90: 1.645, 0.95: 1.96, 0.99: 2.576}.get(coverage, 1.645)
            return round(max((iqr / 1.349) * z, abs(point_forecast) * 0.001), 6)
    return round(abs(point_forecast) * 0.10, 6)


_CASES = (
    (_GAUSS,),
    (_GAUSS, 0.0, 0.95),
    (_GAUSS, 0.0, 0.99),
    (_GAUSS, 0.0, 0.80),
    (_GAUSS, 0.0, 0.926),
    (_GAUSS, 5000.0),
    (_TIGHT,),
    (_TIGHT, 10000.0),
    (_MIXED,),
    (_SHORT, 100.0),
    (_CONST,),
    (_CONST, 100.0),
    (None, 100.0),
    (None, -25.0),
    (_GAUSS, -100.0),
    (_GAUSS, 0.5, 0.95),
)

FALLBACK_CONTRACT = Contract(
    name="compute_conformal_fallback_width",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected(*args),
    cases=_CASES,
)


def test_the_conformal_fallback_contract_holds():
    assert FALLBACK_CONTRACT.check(compute_conformal_fallback_width) == len(_CASES)


def test_the_iqr_scaled_formula_reproduces():
    assert compute_conformal_fallback_width(_GAUSS) == 1.450532
    assert compute_conformal_fallback_width(_GAUSS, 0.0, 0.95) == 1.728294
    assert compute_conformal_fallback_width(_GAUSS, 0.0, 0.99) == 2.271472
    assert compute_conformal_fallback_width(_TIGHT) == 0.744219


def test_the_z_map_and_unknown_coverage_fallback():
    # 0.95 and 0.99 scale exactly by their z-values over 0.90.
    w90 = compute_conformal_fallback_width(_GAUSS)
    w95 = compute_conformal_fallback_width(_GAUSS, 0.0, 0.95)
    assert abs((w95 / w90) - (1.96 / 1.645)) < 1e-6
    # Unknown coverages fall back to z = 1.645: identical to 0.90.
    assert compute_conformal_fallback_width(_GAUSS, 0.0, 0.80) == w90
    assert compute_conformal_fallback_width(_GAUSS, 0.0, 0.926) == w90


def test_the_forecast_floor_only_bites_past_the_iqr_width():
    assert compute_conformal_fallback_width(_GAUSS, 5000.0) == 5.0  # max(1.45, 5.0)
    assert compute_conformal_fallback_width(_TIGHT, 10000.0) == 10.0
    assert compute_conformal_fallback_width(_CONST) == 0.0  # IQR 0, no forecast
    assert compute_conformal_fallback_width(_CONST, 100.0) == 0.1  # floor wins


def test_nan_residuals_are_dropped():
    # 10 NaN + 16 real: still >= 10, so the IQR path runs on the real values.
    assert compute_conformal_fallback_width(_MIXED) == 1.688388


def test_the_percentage_fallback_for_missing_or_short_data():
    assert compute_conformal_fallback_width(_SHORT, 100.0) == 10.0
    assert compute_conformal_fallback_width(None, 100.0) == 10.0
    assert compute_conformal_fallback_width(None, -25.0) == 2.5
    assert compute_conformal_fallback_width(_GAUSS, -100.0) == 1.450532


def test_the_contract_refuses_the_fixed_z_mutation():
    def fixed_z(residuals, point_forecast: float = 0.0, coverage: float = 0.90):
        """Bad: ignores coverage entirely, always z = 1.645."""
        if residuals is not None:
            arr = np.asarray(residuals, dtype=float)
            arr = arr[~np.isnan(arr)]
            if len(arr) >= 10:
                iqr = float(np.percentile(arr, 75) - np.percentile(arr, 25))
                return round(max((iqr / 1.349) * 1.645, abs(point_forecast) * 0.001), 6)
        return round(abs(point_forecast) * 0.10, 6)

    assert fixed_z(_GAUSS, 0.0, 0.95) != compute_conformal_fallback_width(_GAUSS, 0.0, 0.95)
    try:
        FALLBACK_CONTRACT.check(fixed_z)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the coverage-blind width.
        pass
    else:
        raise AssertionError("the clause accepted a coverage-blind width")


def test_the_contract_refuses_the_missing_floor_mutation():
    def no_floor(residuals, point_forecast: float = 0.0, coverage: float = 0.90):
        """Bad: missing the max(width, pf*0.001) floor."""
        if residuals is not None:
            arr = np.asarray(residuals, dtype=float)
            arr = arr[~np.isnan(arr)]
            if len(arr) >= 10:
                iqr = float(np.percentile(arr, 75) - np.percentile(arr, 25))
                z = {0.90: 1.645, 0.95: 1.96, 0.99: 2.576}.get(coverage, 1.645)
                return round((iqr / 1.349) * z, 6)
        return round(abs(point_forecast) * 0.10, 6)

    assert no_floor(_GAUSS, 5000.0) != compute_conformal_fallback_width(_GAUSS, 5000.0)
    try:
        FALLBACK_CONTRACT.check(no_floor)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the floor-free width.
        pass
    else:
        raise AssertionError("the clause accepted a floor-free width")


def test_the_contract_refuses_the_nan_kept_mutation():
    def nan_kept(residuals, point_forecast: float = 0.0, coverage: float = 0.90):
        """Bad: no NaN drop; numpy percentiles propagate NaN."""
        if residuals is not None:
            arr = np.asarray(residuals, dtype=float)
            if len(arr) >= 10:
                iqr = float(np.percentile(arr, 75) - np.percentile(arr, 25))
                z = {0.90: 1.645, 0.95: 1.96, 0.99: 2.576}.get(coverage, 1.645)
                return round(max((iqr / 1.349) * z, abs(point_forecast) * 0.001), 6)
        return round(abs(point_forecast) * 0.10, 6)

    assert np.isnan(nan_kept(_MIXED))
    try:
        FALLBACK_CONTRACT.check(nan_kept)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse NaN-propagating residuals.
        pass
    else:
        raise AssertionError("the clause accepted NaN-propagating residuals")


def test_the_contract_refuses_the_iqr_on_absolute_mutation():
    def abs_resid(residuals, point_forecast: float = 0.0, coverage: float = 0.90):
        """Bad: IQR on |arr| -- the exact R144 mistake this body fixes."""
        if residuals is not None:
            arr = np.asarray(residuals, dtype=float)
            arr = arr[~np.isnan(arr)]
            if len(arr) >= 10:
                a = np.abs(arr)
                iqr = float(np.percentile(a, 75) - np.percentile(a, 25))
                z = {0.90: 1.645, 0.95: 1.96, 0.99: 2.576}.get(coverage, 1.645)
                return round(max((iqr / 1.349) * z, abs(point_forecast) * 0.001), 6)
        return round(abs(point_forecast) * 0.10, 6)

    assert abs_resid(_GAUSS) != compute_conformal_fallback_width(_GAUSS)
    try:
        FALLBACK_CONTRACT.check(abs_resid)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the half-normal IQR.
        pass
    else:
        raise AssertionError("the clause accepted the half-normal IQR (the R144 mistake)")
