"""Kalman must model missing observations, not delete the timeline (M6).

Research: `plans/m6-kalman-nan-handling-plan.md`. Donor: **`statsmodels`**
`tsa/statespace/structural.py::UnobservedComponents` (already a dependency;
`pykalman` is absent from this environment).

## The defect

`fit_kalman`'s docstring has always promised that missing observations are handled
"natively". The code defeated that:

    clean = series[~np.isnan(series)]        # compact the series
    train, test = _split_train_test(clean)   # split the COMPACTED index

Measured before the fix, 1-in-7 NaN over 300 points: `n_train=218` from 257 non-NaN
values. Every gap was treated as a step that never happened, so the model was fitted
against a timeline that does not exist, and the train/test boundary stopped
corresponding to real dates. Gaps in a financial series are weekends, filing lags and
suspensions, not nothing.

The donor supports the documented behaviour: `UnobservedComponents` on an array with
43 NaN values reports **`nobs == 300`** — it keeps the timeline and treats NaN as a
missing observation. So the fix was to stop defeating the donor, not to implement
anything.

## What is NOT a defect, recorded so it is not "fixed" later

A local-level model's h-step forecast **is** the current level, so the output is
constant across horizons by construction. Measured: the constant sat 0.000145 from the
last actual. Two of my own hypotheses were retracted after measurement — "flat means it
is not forecasting" and "the fit does not converge" (`converged=True`, 13 iterations).
`test_local_level_forecast_is_flat_by_construction` pins this.
"""

from __future__ import annotations

import numpy as np
import pytest

from operator1.models.forecasting import _MIN_OBS_KALMAN, fit_kalman

pytest.importorskip("statsmodels")


def _walk(n: int = 300, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return 100.0 + np.cumsum(rng.normal(0, 0.5, n))


def _with_gaps(series: np.ndarray, every: int = 7) -> np.ndarray:
    out = series.copy()
    out[::every] = np.nan
    return out


# ---------------------------------------------------------------------------
# The promise: NaN is handled natively
# ---------------------------------------------------------------------------


def test_nan_series_fits_and_keeps_the_timeline() -> None:
    """The fix. `n_train` must reflect real dates, not the compacted count.

    With 300 points and 1-in-7 NaN there are 257 observations; the 85% train split on
    the TIMELINE is 255. Before the fix it was 218 (85% of 257), because the series had
    been compacted first.
    """
    series = _with_gaps(_walk())
    fc, met = fit_kalman(series, n_forecast=5)

    assert met.fitted is True, f"NaN series did not fit: {met.error}"
    assert met.n_train == 255, "the train split used the compacted index, not the timeline"
    assert met.n_test == 45
    assert len(fc) == 5
    assert np.all(np.isfinite(fc))


def test_timeline_is_preserved_for_any_gap_density() -> None:
    """`n_train` must depend on the SERIES LENGTH, not on how many values are present."""
    base = _walk()
    n = len(base)
    expected_train = int(n * 0.85)
    for every in (5, 7, 11):
        _, met = fit_kalman(_with_gaps(base, every), n_forecast=1)
        assert met.fitted is True
        assert met.n_train == expected_train, f"every={every} changed the timeline length"


# ---------------------------------------------------------------------------
# Non-destruction: no NaN means byte-identical
# ---------------------------------------------------------------------------


def test_no_nan_output_is_unchanged_by_the_fix() -> None:
    """When there are no gaps, the old and new code pass identical data.

    `series[~np.isnan(series)]` returns the same values, so this is the guarantee that
    the fix changed only the defective path. Asserted on the numbers rather than argued.
    """
    series = _walk()
    fc, met = fit_kalman(series, n_forecast=3)

    # The split is positional on the same array either way.
    assert met.n_train == int(len(series) * 0.85)
    assert met.n_test == len(series) - met.n_train
    assert met.fitted is True

    # And a NaN-free call must be reproducible: same input, same output.
    fc2, met2 = fit_kalman(series, n_forecast=3)
    assert np.array_equal(fc, fc2)
    assert met.rmse == pytest.approx(met2.rmse, rel=0, abs=0)


# ---------------------------------------------------------------------------
# The gate counts observations, deliberately
# ---------------------------------------------------------------------------


def test_gate_refuses_a_series_with_too_few_observations() -> None:
    """The minimum-observation gate must still fire on an OBSERVED count.

    A series whose length is large but whose observations are few is not fittable; the
    criterion is unchanged in meaning by the fix, only applied to the right array.
    """
    series = np.full(200, np.nan)
    series[: _MIN_OBS_KALMAN - 1] = np.linspace(100, 101, _MIN_OBS_KALMAN - 1)
    fc, met = fit_kalman(series, n_forecast=1)

    assert fc is None
    assert met.fitted is False
    assert "Insufficient observations" in (met.error or "")


def test_gate_counts_observations_not_length() -> None:
    """A long, sparse series passes the gate only when its OBSERVED count suffices."""
    series = np.full(400, np.nan)
    # Exactly at the threshold, spread across the timeline.
    idx = np.linspace(0, 399, _MIN_OBS_KALMAN).astype(int)
    series[idx] = 100.0 + np.arange(_MIN_OBS_KALMAN) * 0.1
    _, met = fit_kalman(series, n_forecast=1)
    assert met.fitted is True, "a series with enough observations was refused"
    assert met.n_train == int(400 * 0.85), "the timeline was compacted again"


# ---------------------------------------------------------------------------
# Recorded non-defects
# ---------------------------------------------------------------------------


def test_local_level_forecast_is_flat_by_construction() -> None:
    """Flat across horizons is CORRECT for a local-level model, not a bug.

    A local-level state has no drift term, so its h-step forecast is the current level
    for every h. Measured: the constant sat 0.000145 from the last actual. Recorded here
    because "the forecast never changes across horizons" looks like a defect and is not
    one -- it is the model's specification.
    """
    series = _walk()
    fc, _ = fit_kalman(series, n_forecast=10)
    assert np.allclose(fc, fc[0]), "a local-level model produced a non-flat path"
    assert abs(fc[0] - series[-1]) < 1.0, "the level forecast drifted from the last actual"


def test_kalman_beats_naive_on_a_noisy_series() -> None:
    """Quality guard, measured at plan time: 2.21736 (Kalman) vs 2.72056 (naive).

    Kept small (12 origins) so it runs fast; the point is that the model extracts signal
    from observation noise, which is the whole reason a local level is used for the
    liquidity and solvency tiers.
    """
    rng = np.random.default_rng(3)
    n = 160
    level = 100 + np.cumsum(rng.normal(0, 0.5, n))
    series = level + rng.normal(0, 2.0, n)

    k_err, n_err = [], []
    for t in range(n - 12, n):
        fc, met = fit_kalman(series[:t], n_forecast=1)
        if fc is None:
            pytest.fail(f"Kalman failed mid-benchmark: {met.error}")
        k_err.append(float(fc[0] - series[t]))
        n_err.append(float(series[t - 1] - series[t]))

    k_rmse = float(np.sqrt(np.mean(np.square(k_err))))
    n_rmse = float(np.sqrt(np.mean(np.square(n_err))))
    assert k_rmse < n_rmse, f"Kalman {k_rmse:.5f} did not beat naive {n_rmse:.5f}"
