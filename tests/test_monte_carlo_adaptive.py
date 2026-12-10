"""Phase 5: adaptive sample count -- n_paths becomes an outcome, not a guess.

The capability taken from QuantLib: stop guessing a path count and instead sample
until the simulation's own error bar is below a stated target. A calm utility and
a distressed small-cap stop receiving the same fixed 10,000 paths.

The contract has three branches and all three are tested, because the failure
mode that matters is the *silent* one -- a run that could not reach the target
but reports success anyway.
"""

from __future__ import annotations

import numpy as np
import pytest

from operator1.models.monte_carlo import (
    adaptive_n_paths_for_error,
    run_monte_carlo_adaptive,
)

from tests.test_phase6_monte_carlo import _make_stressed_cache


# ---------------------------------------------------------------------------
# The a-priori bound


def test_apriori_path_count_follows_the_worst_case_bound():
    """N >= 1/(4*se^2), because p(1-p) <= 1/4 for any proportion."""
    assert adaptive_n_paths_for_error(0.05) == 100  # 1/(4*0.0025)
    assert adaptive_n_paths_for_error(0.02) == 625  # 1/(4*0.0004)
    assert adaptive_n_paths_for_error(0.01) == 2500  # 1/(4*0.0001)


def test_apriori_path_count_grows_quadratically_as_the_target_tightens():
    """Halving the target must roughly quadruple the paths."""
    coarse = adaptive_n_paths_for_error(0.02)
    fine = adaptive_n_paths_for_error(0.01)
    assert fine / coarse == pytest.approx(4.0, rel=0.01)


def test_apriori_path_count_rejects_a_non_positive_target():
    for bad in (0.0, -0.01):
        with pytest.raises(ValueError, match="positive"):
            adaptive_n_paths_for_error(bad)


# ---------------------------------------------------------------------------
# Branch 1: a loose target converges with few paths


def test_loose_target_converges_quickly():
    cache = _make_stressed_cache(300)
    out = run_monte_carlo_adaptive(
        cache, target_standard_error=0.05, min_paths=100, max_paths=5000, n_bootstrap=10
    )
    assert out.converged is True
    assert out.achieved_standard_error <= 0.05
    assert out.n_paths_used == 100, "a loose target should stop at min_paths"
    assert out.batches == [100]


# ---------------------------------------------------------------------------
# Branch 2: a tight target converges with more paths


def test_tight_target_uses_more_paths_than_loose():
    cache = _make_stressed_cache(300)
    loose = run_monte_carlo_adaptive(
        cache, target_standard_error=0.05, min_paths=100, max_paths=20000, n_bootstrap=10
    )
    tight = run_monte_carlo_adaptive(
        cache, target_standard_error=0.01, min_paths=100, max_paths=20000, n_bootstrap=10
    )
    assert tight.converged and loose.converged
    assert tight.n_paths_used > loose.n_paths_used
    assert tight.achieved_standard_error < loose.achieved_standard_error
    # The batch history must show the growth, not just the final count.
    assert len(tight.batches) > 1
    assert tight.batches == sorted(tight.batches)


# ---------------------------------------------------------------------------
# Branch 3: an impossible target is reported, never hidden


def test_impossible_target_reports_not_converged():
    """The important branch: hitting max_paths must not look like success."""
    cache = _make_stressed_cache(300)
    out = run_monte_carlo_adaptive(
        cache, target_standard_error=1e-6, min_paths=100, max_paths=400, n_bootstrap=5
    )
    assert out.converged is False, "an unreachable target was reported as converged"
    assert out.achieved_standard_error > 1e-6
    assert out.n_paths_used == 400, "must stop at max_paths"


def test_result_is_still_usable_when_not_converged():
    """Not converging is a precision statement, not a failure to produce a result."""
    cache = _make_stressed_cache(300)
    out = run_monte_carlo_adaptive(
        cache, target_standard_error=1e-9, min_paths=100, max_paths=400, n_bootstrap=5
    )
    assert out.converged is False
    assert out.result.fitted is True
    assert out.result.survival_probability, "a usable result must still be returned"
    assert all(np.isfinite(v) for v in out.result.survival_probability.values())


# ---------------------------------------------------------------------------
# Argument handling


def test_n_paths_cannot_be_passed_by_the_caller():
    """Two sources of truth for the path count is the bug this prevents."""
    cache = _make_stressed_cache(300)
    with pytest.raises(TypeError, match="n_paths"):
        run_monte_carlo_adaptive(cache, n_paths=1000)


def test_bounds_are_validated():
    cache = _make_stressed_cache(300)
    with pytest.raises(ValueError, match="min_paths"):
        run_monte_carlo_adaptive(cache, min_paths=500, max_paths=100)
    with pytest.raises(ValueError, match="growth"):
        run_monte_carlo_adaptive(cache, growth=1.0)


def test_fixed_default_is_untouched():
    """The adaptive path is opt-in; the fixed entry point must not change."""
    import inspect

    from operator1.models.monte_carlo import run_monte_carlo

    sig = inspect.signature(run_monte_carlo)
    assert "target_standard_error" not in sig.parameters, (
        "run_monte_carlo gained a tolerance parameter; adaptivity must stay opt-in"
    )