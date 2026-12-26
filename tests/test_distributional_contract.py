"""`distributional` publishes a conditional MEAN and a separate sigma (M4).

**M4's recorded claim was wrong, and this file is what keeps it from coming back.**

`plans/model-quality-ledger.md` recorded: *"Produces a conditional sigma, registered
under a level variable name (`close`). Category error waiting to enter a mean."* The
code carried the same claim in a comment: *"fit_distributional's forecast column is a
conditional sigma, not a point path."*

Both are inverted. Measured, and the donor contract says the same thing:

| Evidence | Value |
|---|---|
| returned forecast on a series with real signal | **100.5635** |
| expected conditional mean `100 + 3*f1[-1]` | **100.5523** |
| `metrics.conditional_sigma` | **0.5365** |
| true 1-step residual std `(close - 100 - 3*f1)` | **0.5144** |

So the returned array is the conditional **mean** at the target's own scale, and the
sigma lives in its own field — no category error, nothing to "fix".

Donor: `stanfordmlgroup/ngboost` `ngboost.py` — `predict()` at :788 is documented
"Point prediction of Y at the points X=x" and is implemented as
`pred_dist(X).predict()`; `pred_dist()` at :741 returns "the conditional distribution
of Y". NGBoost's own public API splits the two, which is what our `(forecasts,
metrics.conditional_sigma)` return does.

A second, stronger claim was also retracted while checking this: I briefly believed
`prediction_aggregator:3633` double-scaled the sigma (`z * sigma * sqrt(horizon_days)`
on top of an already-annualised forecast, inflating a 252d half-width 15.9x). That is
**wrong** — `conditional_sigma` is a *1-step* quantity, so `sigma_h = sigma_1*sqrt(h)`
is the correct random-walk widening. Verified before writing either claim up.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.models.forecasting import fit_distributional


def _signal_frame(n: int = 300, seed: int = 9) -> tuple[pd.DataFrame, float, float]:
    """A stationary target with a real explanatory feature.

    Deliberately NOT a random walk with a noise feature: my first fixture was one,
    and it made `conditional_sigma` (4.60) look 4.6x too large against the 1-day
    change std (1.01). On a random walk the mean model cannot predict *levels*, so a
    large level-residual sigma is correct behaviour, not a defect. That fixture
    produced a false bug report which is recorded here so it is not repeated.
    """
    rng = np.random.default_rng(seed)
    f1 = rng.normal(0, 1, n)
    close = 100 + 3 * f1 + rng.normal(0, 0.5, n)
    idx = pd.date_range("2023-01-01", periods=n, freq="D")
    true_sigma = float(np.std(close - 100 - 3 * f1))
    return pd.DataFrame({"close": close, "f1": f1}, index=idx), true_sigma, float(f1[-1])


def test_returned_value_is_the_conditional_mean_not_a_sigma() -> None:
    """The refutation of M4, asserted directly.

    A sigma cannot sit at the level of the target. If the returned value were a
    conditional sigma it would be on the order of the residual scale (~0.5 here),
    not ~100.
    """
    df, true_sigma, last_f1 = _signal_frame()
    forecast, metrics = fit_distributional(df, "close")

    assert forecast is not None and len(forecast) == 1
    returned = float(forecast[0])

    expected_mean = 100.0 + 3.0 * last_f1
    assert returned == pytest.approx(expected_mean, abs=1.0), (
        f"returned {returned:.4f} is not the conditional mean {expected_mean:.4f}"
    )
    # And it is nowhere near the sigma scale.
    assert returned > 10 * true_sigma, "the returned value is on the sigma scale after all"
    assert metrics.conditional_sigma == pytest.approx(true_sigma, rel=0.2)


def test_sigma_is_a_separate_field_on_the_metrics() -> None:
    """The split is the donor's contract: `predict()` vs `pred_dist()`."""
    df, true_sigma, _ = _signal_frame()
    _, metrics = fit_distributional(df, "close")

    assert metrics.conditional_sigma is not None
    assert metrics.conditional_sigma > 0
    assert np.isfinite(metrics.conditional_sigma)
    assert metrics.conditional_sigma == pytest.approx(true_sigma, rel=0.2), (
        f"sigma {metrics.conditional_sigma:.4f} does not track the true residual "
        f"scale {true_sigma:.4f}"
    )


def test_sigma_is_one_step_so_sqrt_h_widening_is_correct() -> None:
    """Why the consumer's `z*sigma*sqrt(horizon_days)` must NOT be "fixed".

    A 1-step sigma widened by sqrt(h) is the standard random-walk result, so the
    premise is that `conditional_sigma` estimates the **one-step noise term**, not a
    multi-step spread.

    My first version of this test compared sigma to `close.diff().std()` (4.43) and
    declared a failure. That comparison is wrong: `diff().std()` includes the
    *feature-driven* variation (`3*f1` moves a lot), while sigma estimates only the
    irreducible noise. Comparing them is comparing two different quantities — my
    third wrong premise in this file, which is why the "expected" side here is the
    noise term itself.

    The fixture is `close = 100 + 3*f1 + N(0, 0.5)`, so the one-step noise std is
    ~0.5 by construction. If sigma tracks that, it is per-step.
    """
    df, true_sigma, _ = _signal_frame()

    # The irreducible per-step noise: residual after removing the feature effect.
    # (This is `true_sigma`, computed in the fixture, ~0.5 by construction.)
    assert 0.3 < true_sigma < 0.8, "fixture drift: the noise term is no longer ~0.5"

    _, metrics = fit_distributional(df, "close")
    assert metrics.conditional_sigma == pytest.approx(true_sigma, rel=0.25), (
        "conditional_sigma no longer tracks the per-step noise term; the sqrt(h) "
        "widening in prediction_aggregator:3633 would then be wrong and must be revisited"
    )

    # Document the trap that fooled me: the raw change std is a DIFFERENT quantity.
    raw_change_std = float(df["close"].diff().std())
    assert raw_change_std > 3 * true_sigma, (
        "expected the feature-driven variation to dominate the raw change std; if this "
        "fails, the fixture no longer has a strong feature and the comparison above "
        "stops being meaningful"
    )


def test_forecast_values_are_a_flat_single_point() -> None:
    """`_horizon_values` on a 1-element array yields the same value for every horizon.

    Recorded as a limitation rather than asserted as correct: the distributional
    mean is a single conditional-mean estimate, so all four horizons currently carry
    it. That is a modelling limitation (no explicit h-step mean path), not the
    category error M4 claimed. Changing it would be a new model and, per the
    standing rule, needs an expert structure first.
    """
    from operator1.models.forecasting import _horizon_values

    df, _, _ = _signal_frame()
    forecast, _ = fit_distributional(df, "close")
    values = _horizon_values(forecast)
    assert set(values) == {"1d", "5d", "21d", "252d"}
    assert len(set(values.values())) == 1, "the mean path is no longer a flat single point"
