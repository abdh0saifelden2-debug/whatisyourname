"""Quasi-Monte Carlo draws: each PATH is one point in `n_steps` dimensions.

The inventory's D9. `scipy.stats.qmc.Sobol` provides the sequence, and the draws
seam added in phase 4 is what makes it usable at all -- without a way to inject
draws, there was nowhere to put a QMC sequence.

**The first implementation was wrong, and worse than doing nothing.** It built a
1-D Sobol sequence and reshaped it into `(paths, steps)`. That is the natural
reading of "generate normals for the grid" and it is incorrect: consecutive 1-D
Sobol points are anti-sorted, so each row of the reshape spans a narrow *ordered*
slice of the sequence and comes out biased rather than centred on zero.

Measured against a 200k-path ground truth (mean absolute error on the mean
terminal factor):

| N | 1-D reshape (wrong) | d=n_steps (correct) | pseudo-random |
|---|---|---|---|
| 250 | 0.007810 | **0.002338** | 0.006260 |
| 500 | 0.007132 | **0.001344** | 0.004965 |
| 1000 | 0.007097 | **0.000789** | 0.003497 |

The wrong version was worse than pseudo-random and its error did not fall with N.
The correct version is 2.7x-4.4x more accurate and converges closer to O(N^-1).

**The measurement trap that nearly hid this:** the first comparison used
*variance across draws*, which reported a 99% "variance reduction" for the wrong
implementation -- because fixing one dimension makes every draw sit on an
anti-sorted lattice, so draws barely differ from each other. Low across-draw
variance is not accuracy; it can be the signature of a biased sampler. Accuracy
must be measured against a ground truth.
"""

from __future__ import annotations

import numpy as np
import pytest

from operator1.models.monte_carlo import (
    RegimeDistribution,
    generate_normal_draws,
    generate_qmc_normal_draws,
    simulate_return_paths,
)

REGIMES = [
    RegimeDistribution(regime_label="a", mean=0.0004, std=0.012),
    RegimeDistribution(regime_label="b", mean=-0.0006, std=0.022),
]
TRANSITION = np.array([[0.9, 0.1], [0.3, 0.7]])


def _terminal(seed: int, n_paths: int, steps: int, generator) -> float:
    draws = generator(n_paths, steps, seed)
    rp, _ = simulate_return_paths(
        n_paths,
        steps,
        0,
        TRANSITION,
        REGIMES,
        np.random.default_rng(0),  # regime path fixed: only the draws vary
        normal_draws=draws,
    )
    return float(np.exp(rp.sum(axis=1)).mean())


# ---------------------------------------------------------------------------
# Shape and interface


@pytest.mark.parametrize("engine", ["sobol", "halton"])
def test_output_matches_the_draws_seam_contract(engine):
    z = generate_qmc_normal_draws(300, 21, seed=0, engine=engine)
    assert z.shape == (300, 21)
    assert np.isfinite(z).all()


def test_standard_normal_marginal():
    z = generate_qmc_normal_draws(2000, 1, seed=0)
    assert abs(z.mean()) < 0.02
    assert abs(z.std() - 1.0) < 0.02


def test_deterministic_for_a_given_seed():
    a = generate_qmc_normal_draws(100, 10, seed=7)
    b = generate_qmc_normal_draws(100, 10, seed=7)
    np.testing.assert_array_equal(a, b)


def test_different_seeds_give_different_draws():
    a = generate_qmc_normal_draws(100, 10, seed=1)
    b = generate_qmc_normal_draws(100, 10, seed=2)
    assert not np.array_equal(a, b)


def test_unknown_engine_is_rejected():
    with pytest.raises(ValueError, match="unknown QMC engine"):
        generate_qmc_normal_draws(10, 10, engine="nope")


def test_degenerate_sizes_do_not_raise():
    assert generate_qmc_normal_draws(0, 10).shape == (0, 10)
    assert generate_qmc_normal_draws(10, 0).shape == (10, 0)


def test_unscrambled_path_is_finite():
    """Un-scrambled sequences start at exactly 0, which ppf maps to -inf."""
    z = generate_qmc_normal_draws(64, 8, scramble=False)
    assert np.isfinite(z).all()


# ---------------------------------------------------------------------------
# The property that makes it worth using: accuracy against ground truth


def test_rows_are_centred_not_ordered():
    """The specific defect of the 1-D reshape: rows came out ordered, not centred.

    A correct sampler gives each path a set of normals whose mean is near zero.
    The wrong version produced rows spanning a narrow ordered slice, so row means
    were systematically spread instead of concentrated at 0.
    """
    z = generate_qmc_normal_draws(200, 32, seed=0)
    row_means = z.mean(axis=1)
    # With 32 steps the standard error of a row mean is ~1/sqrt(32) = 0.177.
    assert abs(row_means.mean()) < 0.05, f"rows are not centred: {row_means.mean()}"
    assert row_means.std() < 0.4, f"row means are spread like an ordered lattice: {row_means.std()}"


def test_qmc_is_more_accurate_than_pseudo_random():
    """The claim that justifies the code, measured against a ground truth.

    This is deliberately an accuracy test, not a variance test: the variance
    across draws reported a 99% improvement for the *wrong* implementation.
    """
    steps = 63
    rng = np.random.default_rng(999)
    rp, _ = simulate_return_paths(200_000, steps, 0, TRANSITION, REGIMES, rng)
    truth = float(np.exp(rp.sum(axis=1)).mean())

    n = 250
    qmc_err, pseudo_err = [], []
    for seed in range(15):
        qmc_err.append(
            abs(
                _terminal(
                    seed,
                    n,
                    steps,
                    lambda a, b, s: generate_qmc_normal_draws(a, b, seed=s),
                )
                - truth
            )
        )
        pseudo_err.append(
            abs(
                _terminal(
                    seed,
                    n,
                    steps,
                    lambda a, b, s: generate_normal_draws(a, b, np.random.default_rng(s)),
                )
                - truth
            )
        )
    assert np.mean(qmc_err) < np.mean(pseudo_err), (
        f"QMC is not more accurate: qmc={np.mean(qmc_err):.6f} pseudo={np.mean(pseudo_err):.6f}"
    )


def test_error_falls_as_paths_increase():
    """A sampler whose error does not improve with N is not converging.

    The wrong (1-D reshape) implementation had error 0.0078 at N=250 and 0.0071
    at N=1000 -- essentially flat. This pins that the correct one improves.
    """
    steps = 63
    rng = np.random.default_rng(999)
    rp, _ = simulate_return_paths(200_000, steps, 0, TRANSITION, REGIMES, rng)
    truth = float(np.exp(rp.sum(axis=1)).mean())

    def mean_err(n_paths: int) -> float:
        errs = []
        for seed in range(12):
            draws = generate_qmc_normal_draws(n_paths, steps, seed=seed)
            rp2, _ = simulate_return_paths(
                n_paths,
                steps,
                0,
                TRANSITION,
                REGIMES,
                np.random.default_rng(0),
                normal_draws=draws,
            )
            errs.append(abs(float(np.exp(rp2.sum(axis=1)).mean()) - truth))
        return float(np.mean(errs))

    small, large = mean_err(250), mean_err(1000)
    assert large < small, f"error did not fall with N: {small:.6f} -> {large:.6f}"
    # A 4x path increase should cut error by well over sqrt(4)=2 if converging
    # faster than pseudo-random.
    assert small / large > 2.0, f"convergence too slow: {small / large:.2f}x"
