"""R418: two-hundred-and-tenth contract -- `analysis.adaptive_model_params.compute_effective_sample_size`,
the Kish effective-sample-size measure over interpolation-confidence weights.

The docstring is unusually explicit, and it records a correction (R142) to its own earlier
claim:

    R142 -- the claim that used to be here was FALSE and I measured it ... Kish's n_eff is
    ``(sum w)^2 / sum(w^2)``, which is **scale-invariant** ... Measured on the real
    generator (500 business days / 4 quarterly filings, conf in [0.255, 0.850]): **n_eff =
    416.4**, not ~20. On a clean series it is exactly n (500). It only drops when the
    weights genuinely differ -- four high-confidence days among 496 low ones gives 158.3.

and the second branch records its own R142 fix: the weights have to **differ** for Kish to
see anything, so a change point is weighted 1.0 and a repeated row carries `ratio`.

The body:

    conf_col = f"interp_confidence_{metric}"
    conf column present  -> w = column filled with 0.5
    metric column present-> dropna; <2 rows -> len; ratio = n_unique/len;
                            w = 1.0 where the row is a change point, ratio otherwise
    neither              -> 0.0
    n_eff = (sum w)^2 / sum(w^2); a sum_w2 under 1e-10 -> 0.0

Measured and pinned:

* **the confidence branch is the Kish formula on the filled column** \u2014 measured:
  `[0.9]*4` -> **4.0** (scale-invariant: uniform weights give exactly n), `[0.9, 0.1,
  0.9, 0.1]` -> **2.4390243902439024**, all-NaN -> **4.0** (the 0.5 fill);
* **the no-confidence branch weights change points 1.0 and repeats `ratio`** \u2014 measured:
  a 12-row series of four distinct values repeated gives **12.0** (every row is a change
  point, so all weights are 1.0), a constant 10-row series gives **3.311926605504588**
  (one change point, nine repeats at ratio = 0.1), and a single row returns **1.0**;
* **a metric with no column and no confidence column returns 0.0** (measured);
* **the `sum_w2 < 1e-10` guard returns 0.0** \u2014 reachable only for an all-zero weight
  vector (the `interp_confidence_*` column all zeros, measured below).

**The discriminating case is the R142 weighting.** A body using UNIFORM weights scaled by
`ratio` (the pre-R142 code) returns **n = 10.0** for the constant 10-row series where the
real body returns **3.31**; the docstring records that this used to be a no-op because Kish
is scale-invariant, and the clause pins the differentiated answer.

**The second discriminating case is the 0.5 fill.** A body passing raw NaN weights to the
formula returns **NaN** for an all-NaN confidence column (measured: the `sum_w2 < 1e-10`
guard does not fire because `NaN < 1e-10` is False); the real body fills 0.5 and returns
**4.0**.

**RECORDED DIVERGENCE (no edit) \u2014 the name versus the value:** the docstring itself says
this returns "how uneven are the confidence weights", NOT "how many real observations", and
names `monitoring/prediction_ledger.estimate_n_real_obs` as what the ledger uses instead. It
is kept as-is because two live callers (`main.py:3088`, `backtest_runner.py:1714`) feed the
value to `compute_nn_hyperparams`; changing the formula would move that model's shape. The
clause pins the measured behaviour.

NOT pinned here: `compute_nn_hyperparams`, `compute_adaptive_min_obs`,
`_compute_hurst_growth_rate`/`compute_hurst_exponent` (R417) and the rest of the module.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.adaptive_model_params import compute_effective_sample_size
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.bdate_range("2024-01-01", periods=12)
_REPEATED = pd.DataFrame({"close": [1.0, 2.0, 3.0, 4.0] * 3}, index=_INDEX)
_CONSTANT = pd.DataFrame({"close": [5.0] * 10}, index=_INDEX[:10])
_SINGLE = pd.DataFrame({"close": [1.0]}, index=_INDEX[:1])
_CONF_UNIFORM = pd.DataFrame({"interp_confidence_close": [0.9] * 4}, index=_INDEX[:4])
_CONF_VARIED = pd.DataFrame({"interp_confidence_close": [0.9, 0.1, 0.9, 0.1]}, index=_INDEX[:4])
_CONF_NAN = pd.DataFrame({"interp_confidence_close": [np.nan] * 4}, index=_INDEX[:4])
_CONF_ZERO = pd.DataFrame({"interp_confidence_close": [0.0] * 4}, index=_INDEX[:4])

_CASES = (
    (_REPEATED, "close"),
    (_CONSTANT, "close"),
    (_SINGLE, "close"),
    (_CONF_UNIFORM, "close"),
    (_CONF_VARIED, "close"),
    (_CONF_NAN, "close"),
    (_CONF_ZERO, "close"),
    (_REPEATED, "nope"),
)


def _expected(cache: pd.DataFrame, metric: str) -> float:
    """The rule the docstring and the R142 comments state."""
    conf_col = f"interp_confidence_{metric}"
    if conf_col in cache.columns:
        w = cache[conf_col].fillna(0.5).values
    elif metric in cache.columns:
        series = cache[metric].dropna()
        if len(series) < 2:
            return float(len(series))
        ratio = len(np.unique(series.values)) / len(series)
        changed = series.ne(series.shift()).to_numpy()
        w = np.where(changed, 1.0, ratio)
    else:
        return 0.0
    sum_w = np.sum(w)
    sum_w2 = np.sum(w**2)
    if sum_w2 < 1e-10:
        return 0.0
    return float((sum_w**2) / sum_w2)


SIZE_CONTRACT = Contract(
    name="compute_effective_sample_size",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        isinstance(result, float) and result == _expected(args[0], args[1])
    ),
    cases=_CASES,
)


def test_the_size_contract_holds():
    assert SIZE_CONTRACT.check(compute_effective_sample_size) == len(_CASES)


def test_the_confidence_branch_is_kish_on_the_filled_column():
    f = compute_effective_sample_size
    assert f(_CONF_UNIFORM, "close") == 4.0, "uniform weights are scale-invariant -> n"
    assert abs(f(_CONF_VARIED, "close") - 2.4390243902439024) < 1e-12
    assert f(_CONF_NAN, "close") == 4.0, "NaN fills to 0.5 -> still uniform -> n"


def test_the_no_confidence_branch_weights_change_points_and_repeats():
    f = compute_effective_sample_size
    assert f(_REPEATED, "close") == 12.0, "every row is a change point -> all weights 1.0"
    assert abs(f(_CONSTANT, "close") - 3.311926605504588) < 1e-12
    assert f(_SINGLE, "close") == 1.0
    assert f(_REPEATED, "nope") == 0.0, "no column at all is 0.0"


def test_an_all_zero_confidence_column_hits_the_sum_w2_guard():
    assert compute_effective_sample_size(_CONF_ZERO, "close") == 0.0


def test_the_contract_refuses_the_pre_r142_uniform_weight_body():
    def pre_r142(cache: pd.DataFrame, metric: str) -> float:
        """The broken shape the docstring records: UNIFORM weights scaled by ratio."""
        conf_col = f"interp_confidence_{metric}"
        if conf_col in cache.columns:
            w = cache[conf_col].fillna(0.5).values
        elif metric in cache.columns:
            series = cache[metric].dropna()
            if len(series) < 2:
                return float(len(series))
            ratio = len(np.unique(series.values)) / len(series)
            w = np.full(len(series), ratio)  # the pre-R142 no-op
        else:
            return 0.0
        sum_w = np.sum(w)
        sum_w2 = np.sum(w**2)
        if sum_w2 < 1e-10:
            return 0.0
        return float((sum_w**2) / sum_w2)

    # uniform ratio weights are scale-invariant: the pre-R142 body returns n (to fp noise)
    assert abs(pre_r142(_CONSTANT, "close") - 10.0) < 1e-9, "the real body returns 3.31"
    try:
        SIZE_CONTRACT.check(pre_r142)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the uniform-weight body.
        pass
    else:
        raise AssertionError("the clause accepted the pre-R142 uniform weights")


def test_the_contract_refuses_a_body_without_the_nan_fill():
    def no_fill(cache: pd.DataFrame, metric: str) -> float:
        """The broken shape: raw NaN weights, so the all-NaN column returns a NaN answer."""
        conf_col = f"interp_confidence_{metric}"
        w = cache[conf_col].values  # no fillna(0.5)
        sum_w = np.sum(w)
        sum_w2 = np.sum(w**2)
        if sum_w2 < 1e-10:
            return 0.0
        return float((sum_w**2) / sum_w2)

    # measured: unfilled NaN weights give a NaN answer (the sum_w2 guard does not fire,
    # because NaN < 1e-10 is False) -- neither 4.0 nor a usable number
    got = no_fill(_CONF_NAN, "close")
    assert got != 4.0 and (got != got), got
    assert compute_effective_sample_size(_CONF_NAN, "close") == 4.0
    try:
        SIZE_CONTRACT.check(no_fill)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unfilled NaN weights.
        pass
    else:
        raise AssertionError("the clause accepted a body without the NaN fill")
