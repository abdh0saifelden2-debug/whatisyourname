"""R427: two-hundred-and-nineteenth contract -- `analysis.adaptive_model_params.
compute_adaptive_mc_params`, the precision-targeted Monte Carlo path count and importance-
sampling tilt.

The docstring states the two outputs, the method and the clamps:

    Path count: precision-targeted for target_se standard error on survival probability
    (Glasserman 2003).
    IS tilt: adaptive exponential tilting proportional to event rarity (Bucklew 2004).
    Returns (n_paths, is_tilt) -- n_paths in [1000, 50000], is_tilt in [0.5, 5.0].

The body: an `scoring_weights` toggle (`monte_carlo.use_adaptive`) can return the configured
pair; else the survival probability comes from the argument, or the last
`survival_probability` row, or **0.90** ("assume healthy"); `p` is clamped to
**[0.01, 0.99]**; **`n_paths = int(p*(1-p) / target_se**2)`** clamped to **[1000, 50000]**;
`p_tail = 1-p`; the vol is the last `volatility_21d` row floored at 0.005, or **0.02**
default; **`if p_tail > 0.01 and annual_vol > 0.01`: `is_tilt = min(-log(p_tail)/annual_vol,
5.0)` else `3.0`**; then `max(0.5, is_tilt)` and `round(is_tilt, 2)`.

Measured and pinned (annualisation factor 15.874507866387544 from
`freq_constants.get_vol_annualization`):

* **the default cache (survival 0.90, vol 0.02) -> (3599, 5.0)** \u2014 the `int(...)` of
  3599.99... and the 5.0 tilt cap;
* **survival 0.5 -> (10000, 2.18)** (n = 0.25/2.5e-5 = 10000, tilt 0.6931/0.31749);
* **survival 0.99 -> (1000, 5.0)** and **0.995 -> the same** (the 0.99 clamp);
  **survival 0.001 -> (1000, 0.5)** (the 0.01 clamp, then the `max(0.5, ...)` floor);
* **an empty cache -> (3599, 5.0)** (the 0.90 "assume healthy" default stands in);
* **a `volatility_21d` column moves the tilt** \u2014 measured 0.05 -> **2.9**; a tiny
  (1e-6) vol is floored at 0.005 and the tilt caps at **5.0**;
* **`target_se=0.01` shrinks the path count** \u2014 measured (1000, 5.0) for survival 0.9.

**The discriminating case is the `p` clamp.** A body without it computes `n_paths` from the
raw survival: measured, survival 0.995 gives `int(0.995*0.005/2.5e-5)` = **199** before the
floor, and survival 0.001 gives **399** \u2014 and the tilt from `1-p` = -0.995 would be
`-log(-0.995)` a domain error. The clause pins the clamped pairs.

**The second discriminating case is the `n = p(1-p)/se^2` formula.** A body using
`1/se^2` alone returns 40000 for survival 0.9 (not 3599), and the tilt's
`-log(p_tail)/annual_vol` is pinned by the 2.18 and 2.9 measurements.

**RECORDED (pinned): `int()` truncation is visible** \u2014 `0.9*0.1/0.005**2 = 3599.999...`
and the body returns **3599**, not 3600; the clause pins the measured truncation so a
`round()` change is caught.

NOT pinned here: the `scoring_weights` override path (it returns whatever the config says),
`compute_bootstrap_spread` (R426), `compute_ohlc_noise_factors` (R425) and the rest of the
module.
"""

from __future__ import annotations

import math

import pandas as pd

from operator1.analysis.adaptive_model_params import compute_adaptive_mc_params
from operator1.contracts import Contract, ContractViolation
from operator1.freq_constants import get_vol_annualization

_IDX = pd.bdate_range("2024-01-01", periods=30)
_CACHE = pd.DataFrame({"survival_probability": [0.9] * 30}, index=_IDX)
_EMPTY = pd.DataFrame()


def _expected(
    cache: pd.DataFrame, preliminary_survival: float | None = None, target_se: float = 0.005
):
    if preliminary_survival is None:
        surv_col = cache.get("survival_probability")
        if surv_col is not None and surv_col.notna().any():
            preliminary_survival = float(surv_col.dropna().iloc[-1])
        else:
            preliminary_survival = 0.90
    p = max(0.01, min(0.99, preliminary_survival))
    n_paths = int(p * (1 - p) / (target_se**2))
    n_paths = max(1000, min(50000, n_paths))
    p_tail = 1.0 - p
    vol = 0.02
    if "volatility_21d" in cache.columns:
        vol_series = cache["volatility_21d"].dropna()
        if not vol_series.empty:
            vol = max(float(vol_series.iloc[-1]), 0.005)
    annual_vol = vol * get_vol_annualization()
    if p_tail > 0.01 and annual_vol > 0.01:
        is_tilt = min(-math.log(p_tail) / annual_vol, 5.0)
    else:
        is_tilt = 3.0
    is_tilt = max(0.5, is_tilt)
    return n_paths, round(is_tilt, 2)


_CASES = (
    (_CACHE,),
    (_CACHE, 0.5),
    (_CACHE, 0.99),
    (_CACHE, 0.995),
    (_CACHE, 0.001),
    (_EMPTY,),
    (_CACHE.assign(volatility_21d=[0.05] * 30),),
    (_CACHE.assign(volatility_21d=[1e-6] * 30),),
    (_CACHE, None, 0.01),
)

MC_CONTRACT = Contract(
    name="compute_adaptive_mc_params",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        tuple(result)
        == tuple(
            _expected(
                args[0],
                args[1] if len(args) > 1 else None,
                args[2] if len(args) > 2 else 0.005,
            )
        )
    ),
    cases=_CASES,
)


def test_the_mc_params_contract_holds():
    assert MC_CONTRACT.check(compute_adaptive_mc_params) == len(_CASES)


def test_the_default_and_the_truncation():
    assert compute_adaptive_mc_params(_CACHE) == (3599, 5.0)
    # int() truncation of 3599.999999999999: note p*(1-p) with p the FLOAT from the
    # DataFrame is 0.08999999999999998 (the literal 0.9*0.1 is 0.09000000000000001 and
    # would give 3600) -- measured with the function's own expression
    p = 0.9
    assert int(p * (1 - p) / (0.005**2)) == 3599


def test_the_survival_clamp_and_the_tilt_formula():
    assert compute_adaptive_mc_params(_CACHE, 0.5) == (10000, 2.18)
    assert compute_adaptive_mc_params(_CACHE, 0.99) == (1000, 5.0)
    assert compute_adaptive_mc_params(_CACHE, 0.995) == (1000, 5.0)
    assert compute_adaptive_mc_params(_CACHE, 0.001) == (1000, 0.5)


def test_the_empty_cache_uses_the_healthy_default_and_vol_moves_the_tilt():
    assert compute_adaptive_mc_params(_EMPTY) == (3599, 5.0)
    assert compute_adaptive_mc_params(_CACHE.assign(volatility_21d=[0.05] * 30)) == (3599, 2.9)
    assert compute_adaptive_mc_params(_CACHE.assign(volatility_21d=[1e-6] * 30)) == (3599, 5.0)


def test_a_larger_target_se_shrinks_the_path_count():
    assert compute_adaptive_mc_params(_CACHE, None, 0.01) == (1000, 5.0)


def test_the_contract_refuses_a_body_without_the_p_clamp():
    def unclamped(
        cache: pd.DataFrame, preliminary_survival: float | None = None, target_se: float = 0.005
    ):
        """The broken shape: no [0.01, 0.99] clamp on p."""
        if preliminary_survival is None:
            preliminary_survival = 0.90
        p = preliminary_survival
        n_paths = int(p * (1 - p) / (target_se**2))
        n_paths = max(1000, min(50000, n_paths))
        p_tail = 1.0 - p
        vol = 0.02
        annual_vol = vol * get_vol_annualization()
        if p_tail > 0.01 and annual_vol > 0.01:
            is_tilt = min(-math.log(p_tail) / annual_vol, 5.0)
        else:
            is_tilt = 3.0
        return n_paths, round(max(0.5, is_tilt), 2)

    # measured: without the clamp, p=0.995 -> p_tail=0.005 (not > 0.01) -> tilt 3.0,
    # while the real body clamps p to 0.99 whose 1-0.99 (0.010000000000000009) IS > 0.01
    # -> tilt capped at 5.0
    got = unclamped(_CACHE, 0.995)
    assert got == (1000, 3.0), got
    assert compute_adaptive_mc_params(_CACHE, 0.995) == (1000, 5.0)
    try:
        MC_CONTRACT.check(unclamped)
    except (ContractViolation, ValueError):
        # INTENTIONAL: the clause must refuse the unclamped body.
        pass
    else:
        raise AssertionError("the clause accepted a body without the p clamp")


def test_the_contract_refuses_a_body_without_the_p_one_minus_p_factor():
    def no_factor(
        cache: pd.DataFrame, preliminary_survival: float | None = None, target_se: float = 0.005
    ):
        """The broken shape: n = 1/se^2 alone (no p(1-p))."""
        if preliminary_survival is None:
            preliminary_survival = 0.90
        p = max(0.01, min(0.99, preliminary_survival))
        n_paths = int(1.0 / (target_se**2))
        n_paths = max(1000, min(50000, n_paths))
        p_tail = 1.0 - p
        vol = 0.02
        annual_vol = vol * get_vol_annualization()
        if p_tail > 0.01 and annual_vol > 0.01:
            is_tilt = min(-math.log(p_tail) / annual_vol, 5.0)
        else:
            is_tilt = 3.0
        return n_paths, round(max(0.5, is_tilt), 2)

    assert no_factor(_CACHE)[0] == 40000, "the real body returns 3599"
    try:
        MC_CONTRACT.check(no_factor)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the p(1-p)-less body.
        pass
    else:
        raise AssertionError("the clause accepted a body without the p(1-p) factor")
