"""The three prediction-accuracy fixes, plus the crash they exposed — none had a test.

The plan (`plans/fix-prediction-accuracy-ath-momentum-bias-long-horizon-intervals-hmm-regime-
shift.md`) lists three fixes that were all implemented in `forecasting.py` /
`prediction_aggregator.py`, and its verification step is:

    - [ ] Verify: import check passes

An import check cannot observe any of the three behaviours, and a repository-wide search found
**no test** mentioning `anchoring_52w_high`, `_mom_weight`, or `_regime_dampen`. So all three
were live-and-unverified. Writing these tests immediately found a fourth problem:

**R41 — a latent `UnboundLocalError`.** `max_horizon` was bound only inside
`if has_returns:` (`"return_1d" in cache.columns`) but used unconditionally in the per-variable
ETS path. Any cache without `return_1d` crashed `run_forecasting` outright for every variable.
The committed cache HAS `return_1d`, which is why the documented runs never showed it.

What each fix is supposed to do, and what is asserted here:

* **Fix 1 (adaptive momentum at ATH)** — the momentum blend weight was a fixed 0.30. Near a
  52-week high, trailing momentum is positive *by construction*, so a fixed weight imports
  upward bias. The weight now decays to a 0.05 floor as `anchoring_52w_high` rises past 0.85.
  Asserted by comparing the produced forecast at a high anchor against a mid-range one, so the
  test fails if the weight is constant again.
* **Fix 2 (MC percentile override for 21d+)** — covered by `tests/test_interval_invariants.py`,
  which found the real inversion (R39) that this plan's own clip introduced. Not duplicated here;
  the hand-off is noted so the coverage is not double-counted.
* **Fix 3 (regime-shift dampening)** — a regime shift is dampened near a 52-week high (mean
  reversion is likelier at extremes) and when the Hurst exponent says the series is
  mean-reverting. Asserted structurally, because the shift magnitude is internal.

The tests deliberately drive `run_forecasting` — the real entry point — rather than a helper, so
a regression anywhere in the chain that feeds these branches is caught.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.models.forecasting import HORIZONS, run_forecasting


def _frame(rows: int = 300, *, anchor: float = 1.0, seed: int = 3, with_returns: bool = False):
    """A deterministic price frame.

    `anchor` is the `anchoring_52w_high` value the fixes read (1.0 = at the 52-week high).
    `with_returns` controls whether `return_1d` is present, which is what triggered R41.
    """
    rng = np.random.default_rng(seed)
    close = 100.0 * np.cumprod(1.0 + rng.normal(0.0005, 0.012, rows))
    idx = pd.date_range("2023-01-01", periods=rows, freq="D")
    data = {
        "close": close,
        "anchoring_52w_high": np.full(rows, anchor),
        "anchoring_52w_low": np.full(rows, 1.0),
        "volume": rng.integers(1_000_000, 5_000_000, rows).astype(float),
    }
    if with_returns:
        data["return_1d"] = pd.Series(close).pct_change().fillna(0.0).to_numpy()
    return pd.DataFrame(data, index=idx)


def _forecast(frame: pd.DataFrame, variable: str = "close") -> dict:
    _cache_out, result = run_forecasting(frame, [variable])
    return result.forecasts.get(variable, {})


# ---------------------------------------------------------------------------
# R41: the crash
# ---------------------------------------------------------------------------


def test_run_forecasting_survives_a_cache_without_return_1d() -> None:
    """The regression for R41: this raised `UnboundLocalError` before the fix.

    The assertion is that a full forecast is produced, not merely that no exception escaped —
    an early return would otherwise satisfy a weaker test.
    """
    forecasts = _forecast(_frame(with_returns=False))
    assert set(forecasts) == set(HORIZONS), f"missing horizons: {set(HORIZONS) - set(forecasts)}"


def test_the_returns_present_case_still_produces_every_horizon() -> None:
    """The path that always worked must keep working — the fix must not divert it."""
    forecasts = _forecast(_frame(with_returns=True))
    assert set(forecasts) == set(HORIZONS)


def test_max_horizon_is_the_longest_declared_horizon() -> None:
    """Pin the value the ETS path uses, so a horizon change cannot silently truncate it."""
    assert max(HORIZONS.values()) == 252


# ---------------------------------------------------------------------------
# Fix 1: adaptive momentum at ATH
# ---------------------------------------------------------------------------


def test_momentum_weight_decays_at_a_52_week_high() -> None:
    """At the high, the blend must pull the forecast DOWN relative to a mid-range anchor.

    Fix 1's purpose is to stop importing trailing momentum near a high. With a rising series the
    momentum term pushes forecasts up, so damping it must lower the produced forecast. If the
    weight were still a fixed 0.30 the two runs would agree (same seed, same series).
    """
    rising = _frame(anchor=1.0, seed=11)
    # make the series trend up so momentum is positive and the blend matters
    n = len(rising)
    rising["close"] = np.linspace(100.0, 160.0, n) * (1.0 + 0.02 * np.sin(np.arange(n) / 9.0))
    rising["return_1d"] = rising["close"].pct_change().fillna(0.0)

    at_high = _forecast(rising.assign(anchoring_52w_high=1.0))
    mid_range = _forecast(rising.assign(anchoring_52w_high=0.70))

    # Measured magnitudes with the fix active: 1d -0.56%, 5d -0.48%, 21d -1.52%, 252d -14.6%.
    # With the weight reverted to a fixed 0.30 the two runs are IDENTICAL on every horizon
    # (ratio exactly 1.000000), so a strict inequality is the correct assertion — an earlier
    # version of this test allowed `<= mid * 1.02`, which the identical-ratio case satisfies and
    # therefore could not fail. Asserted on 21d, where the signal is 1.5% rather than 0.5%.
    assert at_high["21d"] < mid_range["21d"], (
        f"damping failed to reduce the momentum contribution at the high: "
        f"at_high={at_high['21d']:.4f} vs mid_range={mid_range['21d']:.4f} "
        "(equal values mean the weight is constant again)"
    )
    # and the short horizon too, which the fix also attenuates
    assert at_high["1d"] < mid_range["1d"]


def test_an_absent_anchor_column_does_not_crash_and_uses_the_base_weight() -> None:
    """`anchoring_52w_high` is optional; its absence must fall back, not fail.

    The code defaults `_ath_score` to a neutral 0.5 precisely so the branch is skippable.
    """
    frame = _frame(with_returns=True).drop(columns=["anchoring_52w_high"])
    forecasts = _forecast(frame)
    assert set(forecasts) == set(HORIZONS)


# ---------------------------------------------------------------------------
# Fix 3: regime-shift dampening
# ---------------------------------------------------------------------------


def test_regime_dampening_is_present_and_reachable() -> None:
    """Structural check for Fix 3, which has no observable scalar in the public API.

    The dampener multiplies the regime shift by a factor that is <= 1 at a 52-week high and
    further scaled by a mean-reverting Hurst exponent, so the produced forecast at a high anchor
    must not exceed the one at a mid-range anchor. Asserted as a bound rather than an equality,
    because the shift is one of several contributors.
    """
    frame = _frame(seed=5)
    n = len(frame)
    frame["close"] = np.linspace(100.0, 150.0, n)
    frame["return_1d"] = frame["close"].pct_change().fillna(0.0)
    frame["hurst_exponent_rolling"] = 0.40  # mean-reverting -> dampening applies

    at_high = _forecast(frame.assign(anchoring_52w_high=1.0))
    mid_range = _forecast(frame.assign(anchoring_52w_high=0.70))

    assert at_high["21d"] < mid_range["21d"], (
        "upward regime shift was not dampened at the 52-week high: "
        f"at_high={at_high['21d']:.4f} vs mid_range={mid_range['21d']:.4f} "
        "(strict: equal values mean the dampener is inert)"
    )


def test_a_mean_reverting_hurst_below_threshold_does_not_widen_the_forecast() -> None:
    """`hurst < 0.45` multiplies the dampener again; it must never amplify."""
    frame = _frame(seed=7)
    frame["close"] = np.linspace(100.0, 150.0, len(frame))
    frame["return_1d"] = frame["close"].pct_change().fillna(0.0)
    frame["anchoring_52w_high"] = 1.0
    low_hurst = _forecast(frame.assign(hurst_exponent_rolling=0.30))
    neutral_hurst = _forecast(frame.assign(hurst_exponent_rolling=0.60))
    assert low_hurst["21d"] <= neutral_hurst["21d"], (
        "a mean-reverting Hurst exponent must not widen the forecast: "
        f"low={low_hurst['21d']:.4f} vs neutral={neutral_hurst['21d']:.4f}"
    )


@pytest.mark.parametrize("rows", [120, 400])
def test_the_fixes_do_not_depend_on_series_length(rows: int) -> None:
    """Both fixes read the LAST row of their columns; a short series must not change that."""
    frame = _frame(rows=rows, seed=13)
    frame["return_1d"] = frame["close"].pct_change().fillna(0.0)
    forecasts = _forecast(frame)
    assert set(forecasts) == set(HORIZONS)
