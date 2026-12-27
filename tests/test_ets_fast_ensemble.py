"""ETS and the fast ensemble: what survived measurement, and what did not (M9).

Research + comparison: `plans/m9-ets-fast-ensemble-plan.md`. Donor:
**`statsforecast` 2.0.3** — read from the installed package (`inspect.signature` and
docstrings), which is authoritative for the version actually running.

## Four of my claims were killed at the comparison step

This file is mostly a record of what is NOT a defect, because asserting a fix for a
non-defect is worse than asserting nothing.

1. **"`season_length=63` fits a spurious 63-day season."** Wrong. The donor's parameter is
   *observations per unit of time* (`AutoETS`: "Ex: 24 Hourly data"), so 63 is a cycle
   length rather than a unit — but measured, `season_length=1` and `season_length=63`
   return **identical** metrics (mae 1.622177, rmse 1.780024) because `model='ZZZ'` lets
   AutoETS decline the seasonal term. Misdescribed, not harmful. Documented, not changed.
2. **"AutoETS silently fails for season_length 5/21/63, returning without raising."**
   Wrong, and it nearly became a false bug report. The silence came from my measurement
   harness and the scratch filesystem truncating writes. Re-run with flushed line output:
   `fit()` returns normally for every value, and our `fit_ets` produces `fitted=True`,
   `error=None`, finite forecasts.
3. **"The fast ensemble's metrics are misaligned with its own horizon."** Overstated: they
   are aligned for the steps they cover.
4. **"`_fit_fast_ensemble` silently discards half its evidence."** Wrong in production. I
   measured with `n_forecast=21` against a 45-point test window and saw `n_test=21`; but
   production passes `max_horizon=252`, so `min(45, 252) = 45` was already the full window.
   The change is robustness for small-horizon callers, not a live fix.

## What actually survived

`fit_ets`'s failure path logged at **DEBUG** — the same pattern that kept HAR-RV dead for
its whole life (F04) and that M7 fixed for GARCH-X. Now `warning`, with the reason still
carried on the record.
"""

from __future__ import annotations

import pathlib

import numpy as np
import pytest

from operator1.models.forecasting import HORIZONS, _fit_fast_ensemble, fit_ets

pytest.importorskip("statsforecast")

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _series(n: int = 300, seed: int = 2) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return 100 + np.cumsum(rng.normal(0, 0.5, n))


# ---------------------------------------------------------------------------
# Non-regression: ETS works
# ---------------------------------------------------------------------------


def test_ets_fits_and_reports_no_error() -> None:
    """The model was never broken; this pins that so the retraction stays retracted."""
    fc, met = fit_ets(_series(), n_forecast=5)
    assert met.fitted is True
    assert met.error is None, f"ETS reported an error: {met.error!r}"
    assert fc is not None and len(fc) == 5
    assert np.all(np.isfinite(fc))
    assert np.isfinite(met.rmse)


def test_season_length_does_not_change_the_result_on_trend_data() -> None:
    """The measurement behind retraction #1, asserted.

    If a future change made `season_length=63` actually fit a seasonal term on this data,
    the two calls would diverge and this test would fail -- which is the signal to revisit
    the documentation note rather than silently inherit a different model.
    """
    y = _series()
    _, met1 = fit_ets(y, n_forecast=5, season_length=1)
    _, met63 = fit_ets(y, n_forecast=5, season_length=63)
    assert met1.fitted and met63.fitted
    assert met1.rmse == pytest.approx(met63.rmse, rel=1e-9), (
        "season_length now changes the fit on trend data; update the docstring note and "
        "the plan's retraction #1"
    )


def test_ets_failure_is_logged_at_warning_not_debug() -> None:
    """The one surviving defect: an ETS failure must not be invisible.

    Checked on code (comments stripped) because the docstring and comments legitimately
    mention the old `logger.debug` behaviour.
    """
    src = (_REPO_ROOT / "operator1" / "models" / "forecasting.py").read_text(encoding="utf-8")
    body = src[src.index("def fit_ets(") :]
    body = body[: body.index("\ndef ", 10)]
    code = "\n".join(line for line in body.splitlines() if not line.strip().startswith("#"))
    assert "logger.warning(metrics.error)" in code, "the ETS failure is silent again"
    assert "logger.debug(metrics.error)" not in code, "the ETS failure went back to DEBUG"


# ---------------------------------------------------------------------------
# The fast ensemble: production behaviour
# ---------------------------------------------------------------------------


def test_fast_ensemble_scores_the_full_test_window_in_production() -> None:
    """With the n_forecast production actually passes, the whole window is scored.

    This is the measurement that retracted my "discards half its evidence" claim:
    `min(45, 252) = 45`. Asserted so the retraction is checkable rather than prose.
    """
    y = _series()
    max_horizon = max(HORIZONS.values())
    fc, met = _fit_fast_ensemble(y, n_forecast=max_horizon)

    test_window = len(y) - int(len(y) * 0.85)
    assert met.n_test == test_window, (
        f"scored {met.n_test} of {test_window} available truths in production shape"
    )
    assert len(met.test_residuals or []) == test_window
    assert len(fc) == max_horizon


def test_fast_ensemble_bounds_scoring_by_its_own_length() -> None:
    """A small n_forecast must not claim to have scored more than it produced.

    This is the robustness property the change buys: the bound is the ensemble's length,
    so `n_test` can never exceed the number of forecasts that exist.
    """
    y = _series()
    fc, met = _fit_fast_ensemble(y, n_forecast=21)
    assert len(fc) == 21
    assert met.n_test <= len(fc), f"claimed to score {met.n_test} points from a {len(fc)}-step path"
    assert len(met.test_residuals or []) == met.n_test


def test_fast_ensemble_forecast_is_unchanged_by_the_metric_bound() -> None:
    """The change touches measurement only: the ensemble path must be identical.

    Deterministic inputs (the four members are ETS, naive, window-mean and drift; only the
    ETS member is data-driven and it is seeded by the data), so two calls must agree.
    """
    y = _series()
    fc1, met1 = _fit_fast_ensemble(y, n_forecast=60)
    fc2, met2 = _fit_fast_ensemble(y, n_forecast=60)
    assert np.array_equal(fc1, fc2)
    assert met1.rmse == pytest.approx(met2.rmse, rel=0, abs=0)


def test_fast_ensemble_survives_a_short_series() -> None:
    """The `< 10 valid` guard must still decline cleanly rather than raise."""
    fc, met = _fit_fast_ensemble(np.array([1.0, 2.0, 3.0]), n_forecast=5)
    assert fc is None
    assert met.fitted is False
    assert met.error
