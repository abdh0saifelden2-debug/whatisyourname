"""HAR-RV: the forecast must be the forecast, and its error must be measured (M3/O3/O5).

Research: `plans/m3-har-rv-correctness-plan.md`. Donor: **`bashtage/arch` 8.0.0**
(already a dependency) — `arch/univariate/mean.py:478` `class HARX(ARCHModel)` and
`arch/univariate/base.py:2913` `class ARCHModelForecast`.

THE TRAP, because the donor's own docstring is generic and would mislead a reader:

    mean     : "Forecasts of the conditional mean"
    variance : "Forecasts of the conditional variance"

For HARX fitted to a **variance** target those two descriptions are both literally
true and mean different things. HARX is an `ARCHModel` — a *mean* model — so:

* `forecast().mean` is the conditional mean of the realized-variance target: the
  HAR forecast, which is what the model exists to produce;
* `forecast().variance` is the forecast variance of `y` **around that mean**, whose
  `.residual_variance` component is constant and equals `sigma2`.

Measured on arch 8.0.0, 500-point GARCH-like series:
    mean     [1.335838 1.411947 1.416566]   tracks y.mean()=1.3924, varies by horizon
    variance [4.377198 4.395541 4.395569]   ~= sigma2 = 4.3772
    residvar [4.377198 4.377198 4.377198]   constant

The repo read `.variance`, so the published "volatility_har" was a near-CONSTANT
(sd 0.000129 over 60 origins vs actual vol sd 0.007059), 2.1x too high, and lost to
the naive forecast (rmse 0.013042 vs 0.010807). And because `rmse` was left NaN, the
inverse-RMSE weighter skipped it — the only reason the wrong quantity never entered
a weighted mean. That is M2's lesson repeating: unmeasurable error hides a real bug.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.models.forecasting import (
    _HAR_SYNTHETIC_VAR,
    run_forecasting,
)

pytest.importorskip("arch")


def _clustered_cache(periods: int = 420, seed: int = 11) -> pd.DataFrame:
    """A series with genuine volatility clustering, so HAR has structure to model.

    A flat-vol series would make the constant-output bug nearly undetectable, which
    is part of why it survived: the old test fixture was `rng.normal(0, 0.012, 400)`
    — constant variance by construction.
    """
    rng = np.random.default_rng(seed)
    ret = np.empty(periods)
    v = 0.012**2
    for i in range(periods):
        v = 0.90 * 0.012**2 + 0.08 * (ret[i - 1] ** 2 if i else 0.012**2) + 0.05 * v
        ret[i] = rng.normal(0, np.sqrt(v))
    idx = pd.date_range("2023-01-01", periods=periods, freq="D")
    return pd.DataFrame({"close": 100 * np.exp(np.cumsum(ret)), "return_1d": ret}, index=idx)


def _run(cache=None):
    cache = _clustered_cache() if cache is None else cache
    _, result = run_forecasting(
        cache.copy(), variables=["close"], extra_variables=[], random_state=42, enable_burnout=False
    )
    return result


# ---------------------------------------------------------------------------
# The quantity
# ---------------------------------------------------------------------------


def test_forecast_varies_with_horizon_instead_of_being_constant() -> None:
    """The defect: a constant is the signature of reading a parameter, not a forecast.

    `.variance` == sigma2 for every origin, so the published series had sd 1.3e-4.
    A real conditional forecast must move.
    """
    result = _run()
    values = result.har_vol_forecast
    assert values, "no HAR forecast published"

    spread = max(values.values()) - min(values.values())
    assert spread > 1e-4, (
        f"HAR forecast is effectively constant across horizons (spread {spread:.2e}); "
        "this is the signature of reading forecast().variance (== sigma2) instead of "
        "forecast().mean"
    )
    assert all(v > 0 for v in values.values()), "volatility forecast must be positive"


def test_forecast_is_on_the_same_scale_as_realized_volatility() -> None:
    """A 2.1x level error must not survive: the forecast must be a plausible vol.

    The old constant was ~2.1x the actual realized vol. Bounded generously -- this
    asserts order of magnitude, not accuracy, because the point is to catch reading
    a second-order quantity, not to grade the model.
    """
    cache = _clustered_cache()
    result = _run(cache)
    realized = float(np.sqrt(np.mean(cache["return_1d"].tail(60).values ** 2)))
    f1 = result.har_vol_forecast["1d"]
    ratio = f1 / realized
    assert 0.3 < ratio < 3.0, f"HAR 1d vol {f1:.5f} is not on the scale of realized {realized:.5f}"


def test_conditional_mean_beats_residual_variance_by_construction() -> None:
    """The donor-level check, independent of our wiring.

    Reproduces the measurement in the plan directly against arch, so if arch ever
    changes which attribute means what, this fails here rather than silently
    corrupting the published forecast.
    """
    from arch.univariate import HARX

    cache = _clustered_cache()
    y = pd.Series(cache["return_1d"].values ** 2) * 10000.0
    res = HARX(y, lags=[1, 5, 22]).fit(disp="off", show_warning=False)
    f = res.forecast(horizon=3)

    mean_vals = np.asarray(f.mean.iloc[-1].values, dtype=float)
    var_vals = np.asarray(f.variance.iloc[-1].values, dtype=float)
    resid_vals = np.asarray(f.residual_variance.iloc[-1].values, dtype=float)

    # The residual variance is constant across horizons; the conditional mean is not.
    assert np.ptp(resid_vals) == pytest.approx(0.0, abs=1e-12)
    assert np.ptp(mean_vals) > 0, "forecast().mean is not varying -- wrong attribute again"
    # And the conditional variance tracks sigma2, the residual error variance.
    assert var_vals.mean() == pytest.approx(float(res.params["sigma2"]), rel=0.05)


# ---------------------------------------------------------------------------
# The error
# ---------------------------------------------------------------------------


def test_rmse_is_measured_not_nan() -> None:
    """The old comment claimed "no comparable error exists". That was false.

    `forecast().mean` is in the same units as realized variance, so a rolling-origin
    holdout is directly comparable. A NaN here means the model is excluded from
    weighting -- which is how the wrong quantity stayed invisible.
    """
    result = _run()
    rec = result.har_vol_metrics
    assert rec is not None
    assert np.isfinite(rec.rmse), "HAR-RV reports no measurable error again"
    assert np.isfinite(rec.mae)
    assert rec.n_test >= 20, f"holdout too small to trust: n_test={rec.n_test}"
    assert rec.test_residuals, "no residuals captured, so conformal cannot use them"


def test_rmse_is_not_trivially_zero_or_absurd() -> None:
    """A measured error must be a real number, not a degenerate one."""
    rec = _run().har_vol_metrics
    assert 0.0 < rec.rmse < 1.0, f"implausible vol RMSE: {rec.rmse}"


def test_rmse_beats_a_causal_baseline() -> None:
    """Skill check against baselines a real-time forecaster could actually use.

    My first version of this test compared HAR against the **test window's own
    mean**, which is a look-ahead predictor: no forecaster knows the mean of the
    window it is being scored on. That baseline scored 0.006472 and made a working
    model look broken -- a test bug, not a model bug.

    Measured causally on this fixture (each baseline sees only data before the
    target it predicts):

        trailing-22 mean vol   rmse 0.007900
        trailing-63 mean vol   rmse 0.008390
        expanding mean (causal) rmse 0.007673
        HAR-RV                  rmse 0.007659

    So HAR wins, narrowly. That is the honest claim: on a 420-point series with 60
    origins the margin is small, and asserting a large margin would be inventing
    evidence. The test asserts it beats the naive trailing-22 predictor, which is
    the standard HAR benchmark.
    """
    cache = _clustered_cache()
    ret = cache["return_1d"].values
    rec = _run(cache).har_vol_metrics
    n = len(ret)
    t0 = n - rec.n_test
    realized = np.abs(ret[t0:])  # single-step realized-vol proxy

    # Causal: the 22-period trailing mean available BEFORE each target.
    naive = np.array([np.sqrt(np.mean(ret[t - 22 : t] ** 2)) for t in range(t0, n)])
    naive_rmse = float(np.sqrt(np.mean((naive - realized) ** 2)))

    assert rec.rmse <= naive_rmse, (
        f"HAR rmse {rec.rmse:.6f} is worse than the causal naive predictor {naive_rmse:.6f}"
    )


# ---------------------------------------------------------------------------
# The namespace (O5)
# ---------------------------------------------------------------------------


def test_har_no_longer_collides_with_a_real_variable() -> None:
    """Measured before the fix: `variables=["close","volatility_har"]` left that
    variable with `har_rv` as its only metrics record.

    The block published into `result.forecasts`/`model_used`/`ModelMetrics.variable`,
    the same namespace as real variables, so a same-named column was silently
    overwritten. Now the output is a separate field and the record carries a
    reserved name.
    """
    cache = _clustered_cache()
    _, result = run_forecasting(
        cache.copy(),
        variables=["close", "volatility_har"],
        extra_variables=[],
        random_state=42,
        enable_burnout=False,
    )

    # The real variable keeps its own forecast path: HAR must not be its model.
    assert result.model_used.get("volatility_har") != "har_rv", (
        "HAR-RV overwrote a real variable of the same name again"
    )
    har_records = [m for m in result.metrics if m.model_name == "har_rv"]
    assert har_records and har_records[0].variable == _HAR_SYNTHETIC_VAR
    assert all(m.variable != "volatility_har" for m in har_records)


def test_har_cannot_enter_another_variables_bma() -> None:
    """The containment guarantee the reserved name buys.

    `compute_bma_between_model_std` guards on `m.variable == variable`, so a record
    under the reserved name cannot be pulled into a `close` BMA even now that it has
    a finite RMSE (and therefore appears in `compute_ensemble_weights`).
    """
    from operator1.models.prediction_aggregator import compute_bma_between_model_std

    result = _run()
    har_rec = result.har_vol_metrics
    assert np.isfinite(har_rec.rmse), "precondition: HAR must now be weightable"

    # With only HAR's record present, a `close` BMA has no contributing model.
    std_close = compute_bma_between_model_std([har_rec], {}, "close", "1d")
    assert std_close == 0.0, "HAR records leaked into a close BMA"

    # And under its own reserved name it is not a cache variable either, so nothing
    # else can ask for it through the normal path.
    assert har_rec.variable not in ("close", "return_1d", "volatility_21d", "revenue")
