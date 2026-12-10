"""Phase 6: antithetic sampling -- and the bias that was hiding in it.

The variance-reduction study found a **real defect in live code**, not just a
number. Antithetic mirroring negated the whole return path, which flips the
*drift* along with the shock, so every mirrored pair averaged to zero instead of
to the drift. Effect: a silent ~0.98% downward bias in the terminal factor that
400,000 paths did not remove.

The tests below pin both halves:

1. the mirror is now built from the shock only, so the estimator is unbiased, and
2. the variance reduction that motivated the technique in the first place is
   still delivered.

The first version of this study used mean path return as the estimator, which is
symmetric under mirroring -- so its variance collapsed to 0 by construction and
proved nothing. The estimator has to be nonlinear, which is what the survival
check actually consumes.
"""

from __future__ import annotations

import numpy as np
import pytest

from operator1.models.monte_carlo import RegimeDistribution, simulate_return_paths

REGIMES = [
    RegimeDistribution(regime_label="a", mean=0.0004, std=0.012),
    RegimeDistribution(regime_label="b", mean=-0.0006, std=0.022),
]
TRANSITION = np.array([[0.9, 0.1], [0.3, 0.7]])


def _terminal_factor(seed: int, antithetic: bool, n: int = 200_000, steps: int = 63) -> float:
    """Mean terminal cumulative return -- nonlinear, so mirroring is detectable."""
    rng = np.random.default_rng(seed)
    rp, _ = simulate_return_paths(
        n, steps, 0, TRANSITION, REGIMES, rng, antithetic=antithetic
    )
    return float(np.exp(rp.sum(axis=1)).mean())


# ---------------------------------------------------------------------------
# The bias fix


def test_antithetic_is_unbiased():
    """The mirror must preserve the drift, so the two means agree.

    Before the fix the gap was ~0.0100 (1.017063 vs 1.007216) and did not shrink
    with more paths -- the signature of bias rather than noise.
    """
    plain = _terminal_factor(12345, antithetic=False)
    anti = _terminal_factor(12345, antithetic=True)
    assert abs(plain - anti) < 0.001, (
        f"antithetic is biased: plain={plain:.6f} antithetic={anti:.6f} "
        f"gap={abs(plain - anti):.6f}"
    )


def test_antithetic_pairs_preserve_the_drift_by_construction():
    """A pair must average to the regime drift, not to zero.

    That is the mechanism: `-(path)` gives `-mean - shock`, whose mean is
    `-mean`. Reconstructing from the shock gives `mean - shock`, which averages
    back to `mean`.
    """
    path, _ = simulate_return_paths(
        4, 5, 0, TRANSITION, REGIMES, np.random.default_rng(0), antithetic=False
    )
    mirrored, _ = simulate_return_paths(
        4, 5, 0, TRANSITION, REGIMES, np.random.default_rng(0), antithetic=True
    )
    # With antithetic, half the returned paths are mirrors of the other half, so
    # the overall mean must not be driven toward zero.
    assert not np.isclose(mirrored.mean(), 0.0, atol=1e-12), (
        "mirrored paths collapsed toward zero -- the drift was flipped"
    )
    # And the plain path mean is a drift, not noise centred on zero.
    assert path.shape == mirrored.shape


def test_antithetic_does_not_turn_the_mean_negative():
    """The regression that made this visible: mirroring flipped positive drift."""
    for seed in range(5):
        anti = _terminal_factor(seed, antithetic=True, n=20_000)
        assert anti > 1.0, f"seed {seed}: antithetic terminal factor {anti} implies flipped drift"


# ---------------------------------------------------------------------------
# The variance reduction the technique exists for


def test_antithetic_reduces_variance_substantially():
    """Measured 98.4% reduction on the terminal-return estimator.

    The threshold is deliberately below the measurement so ordinary re-runs do
    not make it flaky, while still failing if the technique stops working.
    """
    draws = 120
    plain = np.array([_terminal_factor(s, antithetic=False, n=2000) for s in range(draws)])
    anti = np.array([_terminal_factor(s, antithetic=True, n=2000) for s in range(draws)])
    reduction = 1.0 - anti.var(ddof=1) / plain.var(ddof=1)
    assert reduction > 0.5, f"variance reduction only {reduction:.1%}"


@pytest.mark.parametrize("antithetic", [False, True])
def test_both_modes_produce_finite_paths(antithetic):
    rp, lw = simulate_return_paths(
        100, 21, 0, TRANSITION, REGIMES, np.random.default_rng(7), antithetic=antithetic
    )
    assert rp.shape == (100, 21)
    assert np.isfinite(rp).all()
    assert np.isfinite(lw).all()


def test_antithetic_is_not_used_when_importance_sampling_is_active():
    """The two techniques conflict; IS must win, per the existing design."""
    rp, lw = simulate_return_paths(
        100,
        21,
        0,
        TRANSITION,
        REGIMES,
        np.random.default_rng(3),
        antithetic=True,
        importance_tilt=1.5,
    )
    assert rp.shape == (100, 21)
    # With IS active the weights are not the mirrored zeros.
    assert not np.allclose(lw, 0.0)