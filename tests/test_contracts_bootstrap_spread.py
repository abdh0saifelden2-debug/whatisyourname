"""R426: two-hundred-and-eighteenth contract -- `analysis.adaptive_model_params.
compute_bootstrap_spread`, the model-ensemble disagreement spread.

The docstring states the purpose and the shape: "Compute prediction interval spread from
model ensemble disagreement. Instead of a fixed percentage, uses the actual spread between
model predictions as the uncertainty measure. Returns float: half-width of the prediction
spread."

The body has a fallback and a formula, with the R144 correction recorded at its site:

    not model_predictions or len < 2  -> abs(first value) * default_spread_pct (0.0 if empty)
    drop NaN values; < 2 surviving    -> the same fallback shape (measured: 0.1 for
                                         {"a": nan, "b": 1.0} -> abs(1.0)*0.1)
    arr = the surviving values; q25/q75 = np.percentile(arr, 25/75); iqr = q75 - q25
    R144: `1.35 * IQR ~= 1 sigma` was wrong by 1.82x; sigma = IQR / 1.349
    spread = sigma_robust * 1.645 / 2.0
    return max(spread, abs(mean(arr)) * 0.001)

Measured and pinned:

* **the formula** \u2014 measured: `{"a": 1.0, "b": 3.0}` -> **0.6097108969607117** and
  `{"a": 1.0, "b": 2.0, "c": 4.0}` -> **0.9145663454410675** (the 2-point and 3-point
  percentile cases);
* **the single-model fallback** \u2014 `{"a": 2.0}` -> **0.2** (abs 2.0 x 0.10) and
  `{"a": 0.0}` -> **0.0**; an empty dict -> **0.0**;
* **the `default_spread_pct` argument** scales that fallback \u2014 measured `{"a": 1.0,
  "b": 2.0}` with `0.2` -> **0.30485544848035584** (the formula, unchanged by the argument
  because two models survived);
* **a NaN model is dropped before the formula** \u2014 measured `{"a": nan, "b": 1.0}` ->
  **0.1** (down to one surviving value, so the fallback applies), and an all-NaN pair ->
  **0.0**;
* the spread is **non-negative**.

**The discriminating case is the R144 division.** The pre-R144 body computed
`sigma_robust = 1.35 * iqr`, which returns **1.110375** for the two-model case where the real
body returns **0.6097108969607117** \u2014 1.82115x the real value, the ratio the R144
comment records. The clause pins the measured value.

**The second discriminating case is the NaN filter.** A body using the raw values returns a
NaN spread for `{"a": nan, "b": 1.0}` (both percentiles NaN) where the real body returns
**0.1** through the fallback.

**A measured fallback quirk (RECORDED, pinned):** with two *surviving* models the
`default_spread_pct` argument is never used; with one, the fallback uses
`abs(that one value) * default_spread_pct`. The clause pins the measured value for
`{"a": nan, "b": 1.0}` (0.1) and for the two-model case with a custom `default_spread_pct`
(0.3048...), so a future change to which branch fires is caught.

NOT pinned here: `compute_adaptive_mc_params`, `compute_ohlc_noise_factors` (R425),
`compute_conflict_event_score` (R424), `compute_confidence_bounds` (R423) and the rest of
the module.
"""

from __future__ import annotations

import math

import numpy as np

from operator1.analysis.adaptive_model_params import compute_bootstrap_spread
from operator1.contracts import Contract, ContractViolation


def _expected(model_predictions: dict[str, float], default_spread_pct: float = 0.10) -> float:
    if not model_predictions or len(model_predictions) < 2:
        vals = list(model_predictions.values()) if model_predictions else [0.0]
        return abs(vals[0]) * default_spread_pct if vals else 0.0
    vals = [v for v in model_predictions.values() if not math.isnan(v)]
    if len(vals) < 2:
        return abs(vals[0]) * default_spread_pct if vals else 0.0
    arr = np.array(vals)
    q25 = float(np.percentile(arr, 25))
    q75 = float(np.percentile(arr, 75))
    iqr = q75 - q25
    sigma_robust = iqr / 1.349
    spread = sigma_robust * 1.645 / 2.0
    return max(spread, abs(float(np.mean(arr))) * 0.001)


_CASES = (
    ({"a": 1.0, "b": 3.0},),
    ({"a": 1.0, "b": 2.0, "c": 4.0},),
    ({"a": 2.0},),
    ({"a": 0.0},),
    ({},),
    ({"a": float("nan"), "b": 1.0},),
    ({"a": float("nan"), "b": float("nan")},),
    ({"a": 1.0, "b": 2.0}, 0.2),
)

SPREAD_CONTRACT = Contract(
    name="compute_bootstrap_spread",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        result == _expected(args[0], args[1] if len(args) > 1 else 0.10)
    ),
    cases=_CASES,
)


def test_the_bootstrap_spread_contract_holds():
    assert SPREAD_CONTRACT.check(compute_bootstrap_spread) == len(_CASES)


def test_the_formula_on_the_two_point_and_three_point_cases():
    assert compute_bootstrap_spread({"a": 1.0, "b": 3.0}) == 0.6097108969607117
    assert compute_bootstrap_spread({"a": 1.0, "b": 2.0, "c": 4.0}) == 0.9145663454410675


def test_the_single_model_fallback_and_the_empty_dict():
    assert compute_bootstrap_spread({"a": 2.0}) == 0.2
    assert compute_bootstrap_spread({"a": 0.0}) == 0.0
    assert compute_bootstrap_spread({}) == 0.0


def test_a_nan_model_is_dropped_to_the_fallback():
    assert compute_bootstrap_spread({"a": float("nan"), "b": 1.0}) == 0.1
    assert compute_bootstrap_spread({"a": float("nan"), "b": float("nan")}) == 0.0


def test_the_custom_default_spread_does_not_change_the_two_model_formula():
    assert compute_bootstrap_spread({"a": 1.0, "b": 2.0}, 0.2) == 0.30485544848035584
    assert compute_bootstrap_spread({"a": 1.0, "b": 3.0}) >= 0.0


def test_the_contract_refuses_the_pre_r144_multiplier():
    def pre_r144(model_predictions: dict[str, float], default_spread_pct: float = 0.10) -> float:
        """The broken shape the R144 comment records: sigma_robust = 1.35 * IQR."""
        vals = [v for v in model_predictions.values() if not math.isnan(v)]
        if len(vals) < 2:
            return abs(vals[0]) * default_spread_pct if vals else 0.0
        arr = np.array(vals)
        iqr = float(np.percentile(arr, 75)) - float(np.percentile(arr, 25))
        spread = (1.35 * iqr) * 1.645 / 2.0
        return max(spread, abs(float(np.mean(arr))) * 0.001)

    got = pre_r144({"a": 1.0, "b": 3.0})
    assert abs(got - 1.110375) < 1e-9, got
    assert compute_bootstrap_spread({"a": 1.0, "b": 3.0}) == 0.6097108969607117
    try:
        SPREAD_CONTRACT.check(pre_r144)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the 1.35x body.
        pass
    else:
        raise AssertionError("the clause accepted the pre-R144 multiplier")


def test_the_contract_refuses_a_body_without_the_nan_filter():
    def no_nan_filter(model_predictions: dict[str, float], default_spread_pct: float = 0.10):
        """The broken shape: NaN values kept, so the percentiles become NaN."""
        if not model_predictions or len(model_predictions) < 2:
            vals = list(model_predictions.values()) if model_predictions else [0.0]
            return abs(vals[0]) * default_spread_pct
        arr = np.array(list(model_predictions.values()))
        iqr = float(np.percentile(arr, 75)) - float(np.percentile(arr, 25))
        spread = (iqr / 1.349) * 1.645 / 2.0
        return max(spread, abs(float(np.mean(arr))) * 0.001)

    got = no_nan_filter({"a": float("nan"), "b": 1.0})
    assert got != 0.1, got
    try:
        SPREAD_CONTRACT.check(no_nan_filter)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unfiltered body.
        pass
    else:
        raise AssertionError("the clause accepted a body without the NaN filter")
