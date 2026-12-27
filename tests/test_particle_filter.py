"""The particle filter's error must measure the particle filter (M11).

Research + comparison: `plans/m11-particle-filter-plan.md`.

## The defect

The reported RMSE was computed by a loop that never touched a particle:

    pf_state = clean[t - 1]
    pred_t   = pf_state + drift_t
    pf_state = clean[t]        # <- assigns the OBSERVATION to the state

So it described a **drift predictor**. Measured, unambiguous proof:

    n_particles=   10 -> rmse=0.7502437051
    n_particles=  500 -> rmse=0.7502437051
    n_particles= 5000 -> rmse=0.7502437051
    process_noise=0.001 / 0.02 / 0.5 -> rmse=0.7502437051
    pure drift predictor            -> rmse=0.7502437051   (10 decimal places)

An error that does not move when the model's parameter moves 500x is not measuring the
model. This is the M2/M3 class — the error was not *missing*, it was *wrong*, which is worse
because it looks authoritative.

## The model itself was fine

Rolling-origin, 20 origins, 1-step: particle filter **0.670445** vs pure drift **0.915792**
(PF better, 0.732x). So nothing about the estimation was broken; only the number published
about it.

## What the fix measures now

    n_particles=10  -> 1.999506      (too few particles: genuinely worse)
    n_particles=100 -> 0.949420
    n_particles=500 -> 0.681909
    process_noise=0.005 -> 0.615447
    process_noise=0.02  -> 0.681909
    process_noise=0.2   -> 1.340921  (over-dispersed: genuinely worse)

The metric now behaves like a real out-of-sample error surface.

## A bug I introduced and had to fix

My first implementation called `fit_particle_filter` inside the validation loop — which ran
its own validation, recursively. Both verification scripts hit the 900s timeout with **zero**
output. The fix is a private `_pf_one_step` helper plus a bounded trailing window; one call
now takes **0.22s**.
"""

from __future__ import annotations

import numpy as np
import pytest

from operator1.models.forecasting import (
    HORIZONS,
    ForecastResult,
    _systematic_resample,
    fit_particle_filter,
)


def _series(n: int = 300, seed: int = 3) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return 100 + np.cumsum(rng.normal(0, 0.5, n))


# ---------------------------------------------------------------------------
# The metric must measure THIS estimator
# ---------------------------------------------------------------------------


def test_metric_responds_to_n_particles() -> None:
    """The core proof. The old metric was invariant across a 500x parameter change."""
    y = _series()
    rmses = [
        fit_particle_filter(y, n_forecast=1, n_particles=k, random_state=42).metrics[0].rmse
        for k in (10, 500)
    ]
    assert all(np.isfinite(rmses)), f"non-finite rmse: {rmses}"
    assert rmses[0] != pytest.approx(rmses[1], rel=1e-6), (
        "the reported rmse is unchanged by n_particles -- it is not measuring the filter"
    )
    # Fewer particles must be worse, not better: 10 is far below what these 500-particle
    # runs need, and the measurement showed 1.999506 vs 0.681909.
    assert rmses[0] > rmses[1], f"10 particles scored better than 500: {rmses}"


def test_metric_responds_to_process_noise() -> None:
    y = _series()
    tight = fit_particle_filter(y, n_forecast=1, process_noise=0.005, random_state=42).metrics[0]
    loose = fit_particle_filter(y, n_forecast=1, process_noise=0.2, random_state=42).metrics[0]
    assert np.isfinite(tight.rmse) and np.isfinite(loose.rmse)
    assert tight.rmse != pytest.approx(loose.rmse, rel=1e-6), (
        "the reported rmse is unchanged by process_noise"
    )
    assert loose.rmse > tight.rmse, "over-dispersed noise scored better than tight noise"


def test_metric_is_not_the_drift_predictor() -> None:
    """The old number equalled a pure drift predictor to 10 decimal places."""
    y = _series()
    clean = y[~np.isnan(y)]
    n = len(clean)
    val_start = max(1, int(n * 0.8))
    errs = []
    pf = clean[val_start - 1]
    for t in range(val_start, n):
        drift = clean[t - 1] - clean[t - 2] if t >= 2 else 0.0
        errs.append((pf + drift - clean[t]) ** 2)
        pf = clean[t]
    drift_rmse = float(np.sqrt(np.mean(errs)))

    reported = fit_particle_filter(y, n_forecast=1, random_state=42).metrics[0].rmse
    assert reported != pytest.approx(drift_rmse, rel=1e-6), (
        f"reported rmse {reported} still equals the drift predictor {drift_rmse}"
    )


# ---------------------------------------------------------------------------
# The record contract
# ---------------------------------------------------------------------------


def test_metrics_are_complete_and_marked_fitted() -> None:
    """`fitted` was never set, so a working model reported as unfitted."""
    m = fit_particle_filter(_series(), n_forecast=5, random_state=42).metrics[0]
    assert m.fitted is True
    assert m.error is None
    assert np.isfinite(m.rmse)
    assert np.isfinite(m.mae), "mae was left nan while rmse was reported"
    assert m.n_test > 0
    assert m.test_residuals, "no residuals captured"


def test_horizon_labels_match_every_other_model() -> None:
    """The old code emitted 1d,2d,3d,... which no consumer looks up."""
    result = fit_particle_filter(_series(), n_forecast=5, random_state=42)
    assert isinstance(result, ForecastResult)
    key = next(iter(result.forecasts))
    assert set(result.forecasts[key]) == set(HORIZONS), (
        f"horizon labels {sorted(result.forecasts[key])} != {sorted(HORIZONS)}"
    )


def test_variable_key_is_not_a_placeholder() -> None:
    """`'target'` was a literal; a real column name must be passable."""
    result = fit_particle_filter(_series(), n_forecast=5, random_state=42, variable="close")
    assert list(result.forecasts) == ["close"]
    # The default is retained for compatibility.
    default = fit_particle_filter(_series(), n_forecast=5, random_state=42)
    assert list(default.forecasts) == ["target"]


def test_seeded_runs_are_reproducible() -> None:
    a = fit_particle_filter(_series(), n_forecast=5, random_state=7)
    b = fit_particle_filter(_series(), n_forecast=5, random_state=7)
    ka = next(iter(a.forecasts))
    kb = next(iter(b.forecasts))
    assert a.forecasts[ka] == b.forecasts[kb]
    assert a.metrics[0].rmse == b.metrics[0].rmse


def test_different_seeds_differ() -> None:
    a = fit_particle_filter(_series(), n_forecast=1, random_state=1).metrics[0].rmse
    b = fit_particle_filter(_series(), n_forecast=1, random_state=2).metrics[0].rmse
    assert a != b, "the estimator is stochastic; two seeds agreeing exactly is suspicious"


def test_runtime_is_bounded() -> None:
    """The backtest must not become the dominant cost.

    My first implementation recursed (validation -> fit -> validation) and both verification
    scripts hit a 900s timeout with zero output. This asserts the bounded version stays fast.
    """
    import time

    t0 = time.time()
    fit_particle_filter(_series(), n_forecast=5, random_state=42)
    elapsed = time.time() - t0
    assert elapsed < 10.0, f"one fit took {elapsed:.1f}s; the backtest is unbounded again"


# ---------------------------------------------------------------------------
# The resampling scheme (verified correct, pinned so it stays so)
# ---------------------------------------------------------------------------


def test_systematic_resample_returns_valid_indices() -> None:
    rng = np.random.default_rng(0)
    weights = rng.random(50)
    weights /= weights.sum()
    idx = _systematic_resample(weights, rng)
    assert len(idx) == len(weights)
    assert idx.min() >= 0 and idx.max() <= len(weights) - 1
    assert np.issubdtype(idx.dtype, np.integer)


def test_systematic_resample_follows_the_weight_mass() -> None:
    """A weight concentrated on one particle must be drawn almost exclusively."""
    rng = np.random.default_rng(0)
    weights = np.zeros(100)
    weights[42] = 1.0
    idx = _systematic_resample(weights, rng)
    assert int(np.sum(idx == 42)) == len(idx), "resampling ignored the weight mass"
