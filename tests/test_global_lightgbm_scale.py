"""`global_lightgbm` must not be order-of-magnitude wrong, and must report its error.

M2 in `plans/model-quality-ledger.md`. Two defects, both measured:

**Scale.** `_fit_global_lightgbm` pools **one** regression across targets spanning
ten orders of magnitude. Measured on a real run:

    var_id      count       mean          std
    close         337  9.885e+01    1.046e+01
    revenue       337  1.116e+09    4.884e+07
    fcf_yield     337  3.579e-02    2.442e-03

with every *feature* also a raw level. A squared-error objective is dominated by
`revenue`, so the tree split on revenue-sized thresholds and extrapolated without
bound for the small-scale targets: `close` 5d came out at **-198413** against an
actual of 83.88 (**2365x** off) and `fcf_yield` at **22195** against 0.040
(**554890x** off), while `revenue` was accurate at 0.988. The fix normalises each
series by its own `SeriesScale` before pooling and inverts after.

**Unmeasured error.** The model reported `rmse=nan`. That excluded it from
`compute_ensemble_weights` (which skips NaN) — the only reason the scale bug never
reached a weighted average — and meant nothing could tell whether its forecasts
were any good, which is why the bug survived. It now computes a per-variable
holdout RMSE in original units.

The bound test below is the one that would have caught the original defect on day
one: before the fix it fails by a factor of 2365.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import numpy as np
import pandas as pd
import pytest

from operator1.models.forecasting import SeriesScale, run_forecasting

#: A generous sanity band. The point is to catch orders-of-magnitude errors, not
#: to assert forecasting accuracy; a 5-day forecast may legitimately be off by tens
#: of percent.
_SANE_LOW, _SANE_HIGH = 0.75, 1.25


def _mixed_scale_cache(periods: int = 400) -> pd.DataFrame:
    """A cache whose variables deliberately span ten orders of magnitude."""
    rng = np.random.default_rng(0)
    idx = pd.date_range("2023-01-01", periods=periods, freq="D")
    ret = rng.normal(0, 0.012, periods)
    return pd.DataFrame(
        {
            "close": 100 * np.exp(np.cumsum(ret)),  # ~1e2
            "return_1d": ret,  # ~1e-3
            "revenue": np.linspace(1e9, 1.2e9, periods),  # ~1e9
            "fcf_yield": np.linspace(0.03, 0.04, periods),  # ~4e-2
        },
        index=idx,
    )


def _lgbm_metrics(result, var: str):
    return next(
        (m for m in result.metrics if m.model_name == "global_lightgbm" and m.variable == var),
        None,
    )


# ---------------------------------------------------------------------------
# SeriesScale
# ---------------------------------------------------------------------------


def test_series_scale_round_trips() -> None:
    """invert(normalise(x)) == x, since the fix depends on it exactly."""
    values = np.linspace(100.0, 130.0, 50)
    scale = SeriesScale.of(values)
    assert np.allclose(scale.invert(float(scale.normalise(values)[7])), values[7])


def test_series_scale_normalises_dimensionlessly() -> None:
    """Different magnitudes must land in the same range -- that is the whole point."""
    small = SeriesScale.of(np.linspace(0.03, 0.04, 100))
    big = SeriesScale.of(np.linspace(1e9, 1.2e9, 100))

    for scale, values in (
        (small, np.linspace(0.03, 0.04, 100)),
        (big, np.linspace(1e9, 1.2e9, 100)),
    ):
        norm = scale.normalise(values)
        assert abs(float(norm.mean())) < 1e-9
        assert 0.5 < float(norm.std()) < 1.5


def test_series_scale_floors_a_constant_series() -> None:
    """A constant segment has std 0; dividing by it would produce inf/nan."""
    scale = SeriesScale.of(np.full(50, 7.0))
    norm = scale.normalise(np.full(50, 7.0))
    assert scale.scale > 0
    assert np.all(np.isfinite(norm))


def test_series_scale_handles_all_nan() -> None:
    scale = SeriesScale.of(np.array([np.nan, np.nan]))
    assert np.isfinite(scale.scale) and scale.scale > 0
    assert np.isfinite(scale.center)


def test_series_scale_is_frozen() -> None:
    """Frozen so a scale cannot be mutated between normalise and invert.

    Asserts the specific exception rather than a blind ``Exception``: a frozen
    dataclass raises ``FrozenInstanceError``, so the narrow form still proves the
    property while failing if the type stops being frozen for another reason.
    """
    scale = SeriesScale.of(np.linspace(1.0, 2.0, 10))
    with pytest.raises(FrozenInstanceError):
        scale.center = 5.0  # type: ignore[misc]


# ---------------------------------------------------------------------------
# The bound test -- fails by 2365x against the pre-fix code
# ---------------------------------------------------------------------------


def test_global_lightgbm_forecast_is_within_a_sane_band() -> None:
    """The defect that survived because nothing measured this model's error.

    Pre-fix ratios: close -2365.4, fcf_yield 554890.4, revenue 0.988. Revenue was
    always fine -- the failure is specific to small-magnitude targets, which is
    exactly what a pooled regression across ten orders of magnitude predicts.
    """
    cache = _mixed_scale_cache()
    _, result = run_forecasting(
        cache,
        variables=["close", "revenue", "fcf_yield"],
        extra_variables=["return_1d"],
        random_state=42,
        enable_burnout=False,
    )

    failures = []
    for var in ("close", "revenue", "fcf_yield"):
        actual = float(cache[var].dropna().iloc[-1])
        metric = _lgbm_metrics(result, var)
        if metric is None or "5d" not in metric.forecast:
            continue
        ratio = metric.forecast["5d"] / actual
        if not (_SANE_LOW <= ratio <= _SANE_HIGH):
            failures.append(f"{var}: ratio {ratio:.4f} (actual {actual:.4g})")

    assert not failures, f"global_lightgbm outside a sane band: {failures}"


def test_global_lightgbm_does_not_degrade_the_large_scale_target() -> None:
    """Revenue was accurate before the fix (0.988) and must stay accurate.

    A normalisation change that fixed the small targets by breaking the large one
    would be a trade, not a fix.
    """
    cache = _mixed_scale_cache()
    _, result = run_forecasting(
        cache,
        variables=["revenue"],
        extra_variables=["return_1d"],
        random_state=42,
        enable_burnout=False,
    )
    actual = float(cache["revenue"].dropna().iloc[-1])
    metric = _lgbm_metrics(result, "revenue")
    if metric is None or "5d" not in metric.forecast:
        pytest.skip("global_lightgbm did not run in this configuration")
    assert 0.9 <= metric.forecast["5d"] / actual <= 1.1


# ---------------------------------------------------------------------------
# The unmeasured error
# ---------------------------------------------------------------------------


def test_global_lightgbm_reports_a_finite_rmse() -> None:
    """`rmse=nan` excluded it from weighting and hid the scale bug.

    A finite per-variable holdout RMSE is what makes "should this model be
    weighted?" an answerable question instead of an assumption.
    """
    cache = _mixed_scale_cache()
    _, result = run_forecasting(
        cache,
        variables=["close", "revenue", "fcf_yield"],
        extra_variables=["return_1d"],
        random_state=42,
        enable_burnout=False,
    )

    checked = 0
    for var in ("close", "revenue", "fcf_yield"):
        metric = _lgbm_metrics(result, var)
        if metric is None:
            continue
        assert metric.rmse is not None and np.isfinite(metric.rmse), (
            f"global_lightgbm/{var} still reports rmse={metric.rmse}"
        )
        assert metric.rmse >= 0.0
        checked += 1
    assert checked > 0, "global_lightgbm produced no metrics records at all"


def test_holdout_rmse_is_in_original_units() -> None:
    """The RMSE must be comparable with other models' RMSE for the same variable.

    Computed in normalised space and scaled back by the variable's own spread, so
    it is a real error in the variable's units -- not a dimensionless number that
    would make a 1e9-magnitude model look as accurate as a 4e-2 one.
    """
    cache = _mixed_scale_cache()
    _, result = run_forecasting(
        cache,
        variables=["close", "revenue", "fcf_yield"],
        extra_variables=["return_1d"],
        random_state=42,
        enable_burnout=False,
    )

    rev = _lgbm_metrics(result, "revenue")
    fcf = _lgbm_metrics(result, "fcf_yield")
    if rev is None or fcf is None or not (np.isfinite(rev.rmse) and np.isfinite(fcf.rmse)):
        pytest.skip("both metrics required")

    # A 1e9-scale target's absolute error must be far larger than a 4e-2-scale one;
    # equal magnitudes would mean the RMSE is still dimensionless.
    assert rev.rmse > fcf.rmse * 1000


def test_normalisation_does_not_change_the_pooled_target_scale() -> None:
    """Every variable's normalised target must be comparable, or pooling recurs.

    This asserts the property the fix establishes, rather than the forecast it
    produces, so it stays meaningful if the model or its hyperparameters change.
    """
    cache = _mixed_scale_cache()
    pooled: dict[str, tuple[float, float]] = {}
    for var in ("close", "revenue", "fcf_yield"):
        values = cache[var].dropna().to_numpy(dtype=float)
        norm = SeriesScale.of(values).normalise(values)
        pooled[var] = (float(np.mean(norm)), float(np.std(norm)))

    for var, (mean, std) in pooled.items():
        assert abs(mean) < 1e-9, f"{var} normalised mean is {mean}"
        assert std == pytest.approx(1.0, abs=0.05), f"{var} normalised std is {std}"
