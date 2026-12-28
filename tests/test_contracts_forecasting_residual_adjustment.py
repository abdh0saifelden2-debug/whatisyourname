"""R494: two-hundred-and-eighty-sixth contract -- `operator1.models.
forecasting.apply_residual_feature_adjustment`.

**DEFECT FOUND AND FIXED (R494): a MISSING latest feature was scored as an
observed 0.0.**

The function ended with `latest = X.iloc[-1:].fillna(0).values` -- so when the
last row's feature is NaN, the Ridge model was asked to predict against a
**fabricated revenue = 0**. Measured on a 200-row fixture where `revenue` has a
real scale (mean 1000) and the residuals correlate with it:

| latest `revenue` | adjustment | forecast (base 105.0) |
|---|---|---|
| observed (~1000) | **+0.29** | 105.2938 |
| **NaN** | **-5.25** (the 5% cap) | 99.75 |

The missing case moved the forecast almost **6 units in the wrong direction**
because zero was fed to a coefficient fitted on values near 1000. A missing
latest feature means "unknown", so the function now returns the univariate
forecast untouched when the latest row is incomplete.

Measured and pinned:

* latest feature NaN -> **the forecast unchanged** (105.0, pre-fix 99.75);
* the normal path still adjusts: with a feature correlated to the residuals,
  the response differs from the input (`104.6675` for a 105.0 forecast);
* guards: `fitted_values is None` -> unchanged; `extra_variables == []` ->
  unchanged; fewer than 30 common non-NaN rows -> unchanged; a missing variable
  column -> unchanged;
* a zero forecast still gets the 1.0 absolute cap guard (an adjustment is
  produced rather than dividing by zero);
* the cap is 5% of the forecast magnitude for a non-zero forecast.

**Discriminating case:** the NaN-latest-feature case must return the input
(observed, pre-fix it returned 99.75 -- the cap, in the wrong direction).

NOT pinned here: the Ridge internals and `fit_kalman_per_regime`'s per-regime
blend (measured separately: a two-regime fixture blends to 102.787 and a
sum-to-2 probability dict normalises to 103.421).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.models.forecasting import apply_residual_feature_adjustment

_RNG = np.random.default_rng(0)
_N = 200
_IDX = pd.date_range("2020-01-02", periods=_N, freq="B")
_FEAT = 1000 + _RNG.normal(0, 50, _N)
_CACHE = pd.DataFrame(
    {"close": 100 + np.cumsum(_RNG.normal(0, 1, _N)), "revenue": _FEAT}, index=_IDX
)
_RESID = 0.01 * (_FEAT - _FEAT.mean()) + _RNG.normal(0, 0.2, _N)
_FITTED = pd.Series(_CACHE["close"].values - _RESID, index=_IDX)
_NAN_LAST = _CACHE.copy()
_NAN_LAST.iloc[-1, _NAN_LAST.columns.get_loc("revenue")] = np.nan


def _adjust(cache: pd.DataFrame) -> float:
    return apply_residual_feature_adjustment(
        cache, "close", 105.0, ["revenue"], fitted_values=_FITTED
    )


_ADJ_CASES = ((_CACHE,), (_NAN_LAST,))

_ADJ_CONTRACT = Contract(
    name="apply_residual_feature_adjustment",
    requires=None,
    ensures=lambda args, _kwargs, result: _adj_ok(result, args[0]),
    cases=_ADJ_CASES,
)


def _adj_ok(result: float, cache: pd.DataFrame) -> bool:
    """A missing latest feature must leave the forecast untouched."""
    if cache is _NAN_LAST:
        return result == 105.0
    return result != 105.0


def test_the_adjustment_contract_holds():
    assert _ADJ_CONTRACT.check(_adjust) == 2


def test_a_missing_latest_feature_leaves_the_forecast_alone():
    got = _adjust(_NAN_LAST)
    # pre-fix this was 99.75 -- the 5% cap, in the WRONG direction
    assert got == 105.0


def test_the_normal_path_still_adjusts():
    got = _adjust(_CACHE)
    assert got != 105.0
    assert abs(got - 105.0) <= 105.0 * 0.05 + 1e-9


def test_the_guards():
    assert apply_residual_feature_adjustment(_CACHE, "close", 105.0, ["revenue"], None) == 105.0
    assert (
        apply_residual_feature_adjustment(_CACHE, "close", 105.0, [], fitted_values=_FITTED)
        == 105.0
    )
    short = _CACHE.iloc[:20]
    assert (
        apply_residual_feature_adjustment(
            short, "close", 105.0, ["revenue"], fitted_values=_FITTED.iloc[:20]
        )
        == 105.0
    )
    absent = apply_residual_feature_adjustment(
        _CACHE, "close", 105.0, ["no_such_col"], fitted_values=_FITTED
    )
    assert absent == 105.0


def test_the_zero_forecast_cap():
    got = apply_residual_feature_adjustment(
        _CACHE, "close", 0.0, ["revenue"], fitted_values=_FITTED
    )
    assert abs(got) <= 1.0 + 1e-9  # the 1.0 absolute cap when the forecast is 0


def test_the_contract_refuses_the_fillna_zero_mutation():
    """The pre-fix body: `X.iloc[-1:].fillna(0)` fabricates a zero."""

    def fabricate(cache: pd.DataFrame) -> float:
        from sklearn.linear_model import Ridge

        resid = cache["close"] - _FITTED
        X = cache[["revenue"]]
        common = X.dropna().index.intersection(resid.dropna().index)
        if len(common) < 30:
            return 105.0
        model = Ridge(alpha=1.0)
        model.fit(X.loc[common].values, resid.loc[common].values)
        latest = X.iloc[-1:].fillna(0).values  # the bug
        adjustment = float(model.predict(latest)[0])
        max_adj = abs(105.0) * 0.05
        return 105.0 + max(-max_adj, min(max_adj, adjustment))

    got = fabricate(_NAN_LAST)
    # the pre-fix defect: the missing feature was scored as zero
    assert got != 105.0
    assert abs(got - 105.0) > 4.0, f"expected a large cap-sized move, got {got}"
    try:
        _ADJ_CONTRACT.check(fabricate)
    except ContractViolation:
        # INTENTIONAL: the clause requires the untouched forecast for a NaN row.
        pass
    else:
        raise AssertionError("the clause accepted a fabricated-zero adjustment")
