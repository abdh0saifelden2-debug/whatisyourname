"""R432: two-hundred-and-twenty-fourth contract -- `analysis.adaptive_model_params.
compute_regime_risk_multiplier`, the HMM regime-volatility survival risk
multiplier.

The docstring says:

    risk_mult = sigma_worst_regime / sigma_best_regime
    Returns float >= 1.0. Typically 1.5 to 5.0.

The body: regime_detector None or missing `regime_label` column -> **the `default`
argument (2.0)**; missing `return_1d` -> default; builds the aligned
ret/regime frame, drops NaN rows, and returns default when fewer than 30 aligned
rows; per regime with **10 or more rows**, computes `std(ret)` (regimes with
fewer than 10 rows are skipped); if fewer than two regimes survive -> default;
`mult = sigma_max / max(sigma_min, 1e-8)` -- the 1e-8 floor means a zero-vol
regime yields a huge ratio that the clamp then caps; **clamped [1.0, 10.0]** and
rounded to 2 dp.

Measured and pinned (seed 11 frames):

* detector None -> **2.0**, with a custom default -> **3.0**; missing columns and
  a 20-row frame -> **2.0**;
* two regimes (calm std 0.01 x60, stress std 0.05 x40) -> **5.43**
  (round(5/1, 2) sharpened by the actual sample stds);
* two equal-std regimes -> **1.09** (noise keeps the ratio just above 1, but
  never below the 1.0 clamp);
* a zero-vol regime (constant returns) -> **10.0**: sigma_min is floored at 1e-8,
  so 0.03/1e-8 clamps to the 10.0 ceiling;
* **one surviving regime** (only one label) -> **2.0** (fewer than two vols);
  **a regime with 9 rows is skipped** (per-group <10), leaving one vol -> **2.0**;
* **NaN rows dropped**: a 40-row frame with 10 NaN returns leaves 30 aligned rows
  (>= the 30 guard) but regime b has only 1 valid row -> skipped -> **2.0**;
* numeric labels {0, 1} stringify and group correctly -> **3.96**.

**Discriminating cases:** the default fallbacks, the [1, 10] clamp, the 1e-8
sigma floor (zero-vol -> 10.0), the per-group >=10 skip, and the >=30 aligned
guard.

Also records the "regime with 9 rows" path: a frame whose only *other* regime has
9 rows returns the default because fewer than two regimes survive the >=10
filter -- measured, not a defect (a 9-row regime's std is not a stable
volatility estimate, same rule family as R420/R428's <10 residual guard).

NOT pinned here: `compute_garman_klass_factor` and the rest of the module.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.analysis.adaptive_model_params import compute_regime_risk_multiplier
from operator1.contracts import Contract, ContractViolation

_RNG = np.random.default_rng(11)


def _two_regime_frame():
    labels = np.array(["calm"] * 60 + ["stress"] * 40)
    rets = np.concatenate([_RNG.normal(0, 0.01, 60), _RNG.normal(0, 0.05, 40)])
    return pd.DataFrame({"return_1d": rets, "regime_label": labels})


def _equal_frame():
    labels = np.array(["a"] * 50 + ["b"] * 50)
    rets = _RNG.normal(0, 0.02, 100)
    return pd.DataFrame({"return_1d": rets, "regime_label": labels})


def _zero_vol_frame():
    labels = np.array(["zero"] * 50 + ["wiggly"] * 50)
    rets = np.concatenate([np.zeros(50), _RNG.normal(0, 0.03, 50)])
    return pd.DataFrame({"return_1d": rets, "regime_label": labels})


def _one_regime_frame():
    rets = _RNG.normal(0, 0.02, 100)
    return pd.DataFrame({"return_1d": rets, "regime_label": np.array(["only"] * 100)})


def _short_frame():
    rets = _RNG.normal(0, 0.02, 20)
    return pd.DataFrame({"return_1d": rets, "regime_label": np.array(["a"] * 10 + ["b"] * 10)})


def _nine_row_regime_frame():
    rets = np.concatenate([_RNG.normal(0, 0.01, 9), _RNG.normal(0, 0.05, 91)])
    return pd.DataFrame({"return_1d": rets, "regime_label": np.array(["few"] * 9 + ["many"] * 91)})


def _nan_frame():
    rets = np.concatenate([np.full(29, 0.01), np.full(10, np.nan), np.full(1, 0.03)])
    return pd.DataFrame(
        {"return_1d": rets, "regime_label": np.array(["a"] * 29 + ["b"] * 10 + ["b"])}
    )


def _numeric_label_frame():
    labels = np.array([0] * 50 + [1] * 50)
    rets = np.concatenate([_RNG.normal(0, 0.01, 50), _RNG.normal(0, 0.04, 50)])
    return pd.DataFrame({"return_1d": rets, "regime_label": labels})


_FRAME = _two_regime_frame()
_EQUAL = _equal_frame()
_ZERO = _zero_vol_frame()
_ONE = _one_regime_frame()
_SHORT = _short_frame()
_NINE = _nine_row_regime_frame()
_NAN = _nan_frame()
_NUM = _numeric_label_frame()
_NO_RET = pd.DataFrame({"regime_label": np.array(["calm"] * 60 + ["stress"] * 40)})
_NO_REG = pd.DataFrame({"return_1d": _FRAME["return_1d"]})
_DETECTOR = object()


def _expected(regime_detector, cache: pd.DataFrame, default: float = 2.0) -> float:
    if regime_detector is None or "regime_label" not in cache.columns:
        return default
    if "return_1d" not in cache.columns:
        return default
    aligned = pd.DataFrame({"ret": cache["return_1d"], "regime": cache["regime_label"]}).dropna()
    if len(aligned) < 30:
        return default
    regime_vols = {}
    for regime, group in aligned.groupby("regime"):
        if len(group) >= 10:
            regime_vols[str(regime)] = float(group["ret"].std())
    if len(regime_vols) < 2:
        return default
    vols = list(regime_vols.values())
    sigma_max = max(vols)
    sigma_min = max(min(vols), 1e-8)
    return round(max(1.0, min(10.0, sigma_max / sigma_min)), 2)


_CASES = (
    (None, _FRAME),
    (None, _FRAME, 3.0),
    (_DETECTOR, _FRAME),
    (_DETECTOR, _EQUAL),
    (_DETECTOR, _ZERO),
    (_DETECTOR, _ONE),
    (_DETECTOR, _SHORT),
    (_DETECTOR, _NINE),
    (_DETECTOR, _NAN),
    (_DETECTOR, _NO_RET),
    (_DETECTOR, _NO_REG),
    (_DETECTOR, _NUM),
)

REGIME_CONTRACT = Contract(
    name="compute_regime_risk_multiplier",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected(*args),
    cases=_CASES,
)


def test_the_regime_risk_multiplier_contract_holds():
    assert REGIME_CONTRACT.check(compute_regime_risk_multiplier) == len(_CASES)


def test_the_missing_inputs_fall_back_to_the_default():
    assert compute_regime_risk_multiplier(None, _FRAME) == 2.0
    assert compute_regime_risk_multiplier(None, _FRAME, 3.0) == 3.0
    assert compute_regime_risk_multiplier(_DETECTOR, _NO_RET) == 2.0
    assert compute_regime_risk_multiplier(_DETECTOR, _NO_REG) == 2.0
    assert compute_regime_risk_multiplier(_DETECTOR, _SHORT) == 2.0


def test_the_two_regime_ratio_reproduces():
    got = compute_regime_risk_multiplier(_DETECTOR, _FRAME)
    assert got == 5.43, got
    assert got >= 1.0


def test_the_clamp_and_the_floor():
    # equal regimes: ratio just above 1, clamped up to >= 1.0
    assert compute_regime_risk_multiplier(_DETECTOR, _EQUAL) == 1.09
    # zero-vol regime: sigma_min floored at 1e-8 -> ratio ~300000 -> clamped to 10.0
    assert compute_regime_risk_multiplier(_DETECTOR, _ZERO) == 10.0


def test_the_fewer_than_two_surviving_regimes_fall_back():
    assert compute_regime_risk_multiplier(_DETECTOR, _ONE) == 2.0
    # 9-row regime skipped by the >= 10 per-group filter -> only one survives
    assert compute_regime_risk_multiplier(_DETECTOR, _NINE) == 2.0


def test_the_nan_drop_and_per_group_guard():
    # 40 rows, 10 NaN -> 30 aligned (passes >= 30), but regime b has 1 valid row
    # -> skipped -> fewer than two vols -> default
    assert compute_regime_risk_multiplier(_DETECTOR, _NAN) == 2.0


def test_numeric_labels_group_correctly():
    assert compute_regime_risk_multiplier(_DETECTOR, _NUM) == 3.96


def test_the_contract_refuses_the_unclamped_mutation():
    def unclamped(regime_detector, cache: pd.DataFrame, default: float = 2.0):
        """Bad: no [1.0, 10.0] clamp."""
        if regime_detector is None or "regime_label" not in cache.columns:
            return default
        if "return_1d" not in cache.columns:
            return default
        aligned = pd.DataFrame(
            {"ret": cache["return_1d"], "regime": cache["regime_label"]}
        ).dropna()
        if len(aligned) < 30:
            return default
        regime_vols = {}
        for regime, group in aligned.groupby("regime"):
            if len(group) >= 10:
                regime_vols[str(regime)] = float(group["ret"].std())
        if len(regime_vols) < 2:
            return default
        vols = list(regime_vols.values())
        sigma_max = max(vols)
        sigma_min = max(min(vols), 1e-8)
        return round(sigma_max / sigma_min, 2)

    assert unclamped(_DETECTOR, _ZERO) != compute_regime_risk_multiplier(_DETECTOR, _ZERO)
    try:
        REGIME_CONTRACT.check(unclamped)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse an unclamped multiplier.
        pass
    else:
        raise AssertionError("the clause accepted an unclamped multiplier")


def test_the_contract_refuses_the_missing_floor_mutation():
    def no_floor(regime_detector, cache: pd.DataFrame, default: float = 2.0):
        """Bad: sigma_min = min(vols) with no 1e-8 floor -> ZeroDivisionError."""
        if regime_detector is None or "regime_label" not in cache.columns:
            return default
        if "return_1d" not in cache.columns:
            return default
        aligned = pd.DataFrame(
            {"ret": cache["return_1d"], "regime": cache["regime_label"]}
        ).dropna()
        if len(aligned) < 30:
            return default
        regime_vols = {}
        for regime, group in aligned.groupby("regime"):
            if len(group) >= 10:
                regime_vols[str(regime)] = float(group["ret"].std())
        if len(regime_vols) < 2:
            return default
        vols = list(regime_vols.values())
        sigma_max = max(vols)
        sigma_min = min(vols)  # no 1e-8 floor
        return round(max(1.0, min(10.0, sigma_max / sigma_min)), 2)

    # The zero-vol regime makes sigma_min exactly 0.0 -> ZeroDivisionError.
    with pytest.raises(ZeroDivisionError):
        no_floor(_DETECTOR, _ZERO)
    # The real body floors sigma_min at 1e-8 and clamps the ratio to 10.0.
    assert compute_regime_risk_multiplier(_DETECTOR, _ZERO) == 10.0
    try:
        REGIME_CONTRACT.check(no_floor)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body without the 1e-8 floor.
        pass
    else:
        raise AssertionError("the clause accepted a body without the 1e-8 floor")


def test_the_contract_refuses_the_wrong_length_guard_mutation():
    def short_guard(regime_detector, cache: pd.DataFrame, default: float = 2.0):
        """Bad: uses < 20 instead of < 30 aligned rows."""
        if regime_detector is None or "regime_label" not in cache.columns:
            return default
        if "return_1d" not in cache.columns:
            return default
        aligned = pd.DataFrame(
            {"ret": cache["return_1d"], "regime": cache["regime_label"]}
        ).dropna()
        if len(aligned) < 20:
            return default
        regime_vols = {}
        for regime, group in aligned.groupby("regime"):
            if len(group) >= 10:
                regime_vols[str(regime)] = float(group["ret"].std())
        if len(regime_vols) < 2:
            return default
        vols = list(regime_vols.values())
        sigma_max = max(vols)
        sigma_min = max(min(vols), 1e-8)
        return round(max(1.0, min(10.0, sigma_max / sigma_min)), 2)

    # A 20-row frame passes the lax guard but the real body returns default.
    assert compute_regime_risk_multiplier(_DETECTOR, _SHORT) == 2.0
    assert short_guard(_DETECTOR, _SHORT) != 2.0
    try:
        REGIME_CONTRACT.check(short_guard)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the lax < 20 aligned guard.
        pass
    else:
        raise AssertionError("the clause accepted a lax aligned-length guard")
