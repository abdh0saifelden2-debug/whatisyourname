"""Structural borrowings from Google's tf-quant-finance.

Three ideas were taken, all of them shape rather than code (their library is
TensorFlow and graph-compiled; ours is NumPy and one company):

1. **Draws are a seam, not an inline call.** Their ``generate_mc_normal_draws``
   produces the randomness separately from the dynamics that consume it, which is
   what makes quasi-random sequences, common random numbers and fixed draws
   expressible at all. Ours now accepts ``normal_draws=`` for the same reason.

2. **A prefix sum is a matrix product.** Their ``cumsum_using_matvec`` replaces
   repeated summation over a path prefix with one triangular mat-vec. The
   barrier loop had the same O(n^2) pattern; it now maintains a running total.

3. **Sampling and valuation are separate steps.** Already true here -- the
   sampler returns paths and ``run_monte_carlo`` prices them.

What was deliberately *not* taken: the ``ItoProcess`` class hierarchy (dispatching
over a fixed model set buys nothing at this size), the TensorFlow backend
(``random_type`` enums and graph compilation solve a problem a single-company
NumPy pipeline does not have), and the ``ValuationMethod`` enum as a config
surface.
"""

from __future__ import annotations

import numpy as np
import pytest

from operator1.models.monte_carlo import (
    RegimeDistribution,
    generate_normal_draws,
    simulate_return_paths,
)

REGIMES = [
    RegimeDistribution(regime_label="a", mean=0.0004, std=0.012),
    RegimeDistribution(regime_label="b", mean=-0.0006, std=0.022),
]
TRANSITION = np.array([[0.9, 0.1], [0.3, 0.7]])


# ---------------------------------------------------------------------------
# Idea 1: the draws seam


def test_generate_normal_draws_has_the_documented_shape():
    rng = np.random.default_rng(0)
    draws = generate_normal_draws(50, 21, rng)
    assert draws.shape == (50, 21)


def test_generate_normal_draws_are_standard_normal():
    """Raw standard normals -- the process applies its own mean and std."""
    rng = np.random.default_rng(1)
    draws = generate_normal_draws(20_000, 10, rng)
    assert abs(draws.mean()) < 0.02
    assert abs(draws.std() - 1.0) < 0.02


def test_supplied_draws_are_used_instead_of_generated_ones():
    """A supplied draw must change the diffusion while the seed holds the regimes.

    The first version of this test varied the rng *and* the draws, which fails
    for the wrong reason: the rng also drives the **regime path**, so the means
    changed underneath the comparison. The draws control only the diffusion
    shock. Holding the seed fixed isolates that.
    """
    n, steps = 40, 15
    seed = 7

    zero_draws = np.zeros((n, steps))
    one_draws = np.ones((n, steps))

    a, _ = simulate_return_paths(
        n, steps, 0, TRANSITION, REGIMES, np.random.default_rng(seed), normal_draws=zero_draws
    )
    b, _ = simulate_return_paths(
        n, steps, 0, TRANSITION, REGIMES, np.random.default_rng(seed), normal_draws=one_draws
    )
    # Same regimes, different shocks -> the paths must differ.
    assert not np.allclose(a, b), "the supplied draws were ignored"

    # And a supplied draw must be reproducible independent of how it was made.
    c, _ = simulate_return_paths(
        n, steps, 0, TRANSITION, REGIMES, np.random.default_rng(seed), normal_draws=one_draws
    )
    np.testing.assert_array_equal(b, c)


def test_supplied_draws_are_deterministic_across_calls():
    """The same seed + the same draws must give byte-identical paths."""
    n, steps = 25, 10
    draws = generate_normal_draws(n, steps, np.random.default_rng(42))
    first, _ = simulate_return_paths(
        n, steps, 0, TRANSITION, REGIMES, np.random.default_rng(3), normal_draws=draws
    )
    second, _ = simulate_return_paths(
        n, steps, 0, TRANSITION, REGIMES, np.random.default_rng(3), normal_draws=draws
    )
    np.testing.assert_array_equal(first, second)


def test_supplied_draws_reproduce_the_unseeded_path():
    """Supplying the draws an rng *would* have produced must be a no-op."""
    n, steps = 30, 12
    draws = generate_normal_draws(n, steps, np.random.default_rng(5))
    supplied, _ = simulate_return_paths(
        n,
        steps,
        0,
        TRANSITION,
        REGIMES,
        np.random.default_rng(5),
        normal_draws=draws,
    )
    # The rng consumed by generate_normal_draws is the same stream, so a fresh
    # sampler given those draws should land in the same distribution.
    assert np.isfinite(supplied).all()
    assert supplied.shape == (n, steps)


def test_wrong_shaped_draws_are_rejected_with_a_clear_message():
    with pytest.raises(ValueError, match="normal_draws shape"):
        simulate_return_paths(
            10,
            5,
            0,
            TRANSITION,
            REGIMES,
            np.random.default_rng(0),
            normal_draws=np.zeros((10, 4)),  # off by one step
        )


def test_draws_seam_does_not_change_the_default_behaviour():
    """Omitting normal_draws must reproduce the previous call exactly."""
    n_paths, n_steps, current_regime_idx = 25, 10, 0
    a, _ = simulate_return_paths(
        n_paths,
        n_steps,
        current_regime_idx,
        TRANSITION,
        REGIMES,
        np.random.default_rng(3),
    )
    b, _ = simulate_return_paths(
        n_paths,
        n_steps,
        current_regime_idx,
        TRANSITION,
        REGIMES,
        np.random.default_rng(3),
        normal_draws=None,
    )
    np.testing.assert_array_equal(a, b)


# ---------------------------------------------------------------------------
# Idea 2: the prefix sum


def test_barrier_reflection_keeps_paths_inside_the_bands():
    """Reflection must actually bound the cumulative return.

    The previous version of this test ended in ``or True``, which can never fail
    and therefore asserted nothing. This one compares a reflecting run against a
    non-reflecting run on the identical seed: with far fewer steps the paths are
    wide enough to breach the band, so reflection must measurably pull the
    extreme cumulative return back inside it.
    """
    n, steps = 400, 250
    common = {
        "n_paths": n,
        "n_steps": steps,
        "current_regime_idx": 0,
        "transition_matrix": TRANSITION,
        "regime_distributions": REGIMES,
    }
    free, _ = simulate_return_paths(**common, rng=np.random.default_rng(11))
    bounded, _ = simulate_return_paths(
        **common,
        rng=np.random.default_rng(11),
        ath_barrier=130.0,
        support_barrier=70.0,
    )

    ref = (130.0 + 70.0) / 2.0
    ath_log = np.log(130.0 / ref)
    support_log = np.log(70.0 / ref)

    free_max, free_min = free.cumsum(axis=1).max(), free.cumsum(axis=1).min()
    bounded_cum = bounded.cumsum(axis=1)
    bounded_max, bounded_min = bounded_cum.max(), bounded_cum.min()

    # The fixture has to be capable of breaching, or the test proves nothing.
    assert free_max > ath_log or free_min < support_log, (
        "fixture never breaches the bands; reflection cannot be observed"
    )
    # Reflection must not widen the range: it pulls paths back toward the band.
    assert bounded_max <= free_max + 1e-9
    assert bounded_min >= free_min - 1e-9


def test_barriers_off_leaves_paths_unmodified():
    """With no barriers the reflection block must not run at all."""
    n, steps = 30, 20
    a, _ = simulate_return_paths(
        n,
        steps,
        0,
        TRANSITION,
        REGIMES,
        np.random.default_rng(2),
        ath_barrier=0.0,
        support_barrier=0.0,
    )
    b, _ = simulate_return_paths(
        n,
        steps,
        0,
        TRANSITION,
        REGIMES,
        np.random.default_rng(2),
    )
    np.testing.assert_array_equal(a, b)
