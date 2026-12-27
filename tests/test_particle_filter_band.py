"""R96: the particle filter must publish the band it computes.

`fit_particle_filter` documented "Uses a swarm of particles to represent the state
distribution", and `particle_filter.predict_next_step` implements a proper p5..p95
band -- but that helper is called by nothing, and the production fit loop collapsed
the swarm to a single weighted mean (`forecasts[step] = np.average(...)`). The one
model whose output IS a distribution published a point estimate, and
`ModelMetrics.quantile_forecasts` (which `prediction_aggregator.py:3635` reads to
widen intervals) stayed None.

These tests fail against the pre-fix fit loop.
"""

from __future__ import annotations

import numpy as np

from operator1.models.forecasting import fit_particle_filter


def _walk(n: int = 300, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return np.cumsum(rng.normal(0, 1, n)) + 100.0


def test_particle_filter_publishes_quantile_forecasts() -> None:
    """Pre-fix this was None: the swarm was averaged and discarded."""
    res = fit_particle_filter(_walk(), n_forecast=5, variable="close", random_state=11)
    q = res.metrics[0].quantile_forecasts
    assert q is not None, (
        "quantile_forecasts is None; the particle filter computed a swarm and threw its "
        "spread away, so `prediction_aggregator`'s quantile-widening path never runs"
    )
    assert set(q) == {0.05, 0.25, 0.50, 0.75, 0.95}


def test_the_band_is_monotonic() -> None:
    """P05 <= P25 <= P50 <= P75 <= P95 -- a crossed band would be unreadable."""
    q = (
        fit_particle_filter(_walk(), n_forecast=5, variable="close", random_state=11)
        .metrics[0]
        .quantile_forecasts
    )
    assert q is not None
    assert q[0.05] <= q[0.25] <= q[0.50] <= q[0.75] <= q[0.95], f"crossed band: {q}"


def test_the_point_forecast_lies_inside_its_own_band() -> None:
    """The R39 class: a point outside its interval. Enforced, not assumed."""
    res = fit_particle_filter(_walk(), n_forecast=5, variable="close", random_state=11)
    q = res.metrics[0].quantile_forecasts
    point = res.forecasts["close"]["1d"]
    assert q is not None
    assert q[0.05] <= point <= q[0.95], (
        f"point {point} sits outside its own band [{q[0.05]}, {q[0.95]}]"
    )


def test_the_band_is_not_degenerate() -> None:
    """A zero-width band would mean the swarm collapsed -- worse than no band."""
    q = (
        fit_particle_filter(_walk(), n_forecast=5, variable="close", random_state=11)
        .metrics[0]
        .quantile_forecasts
    )
    assert q is not None
    assert q[0.95] - q[0.05] > 0.0, "degenerate band: the particle spread was lost"
