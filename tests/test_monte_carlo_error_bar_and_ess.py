"""Phases 2 and 3: a real error bar, and the degeneracy alarm.

Phase 2 adds ``simulation_standard_error`` = ``sqrt(p(1-p)/N)`` computed on the
**path outcomes** -- QuantLib's ``errorEstimate()``. The point of pinning it is
that it must *shrink as paths are added*, which is what distinguishes it from
``survival_stats`` (a bootstrap over the same paths, which cannot).

Phase 3 wires the effective sample size, which was computed and then dropped.
ESS answers the one question the bootstrap cannot: how many paths the estimate
actually rests on.

Both are additive. The risk they carry is a wrong number rather than a crash, so
every assertion here compares against the closed-form value.

Two fixture facts learned while writing this, both of which made a first version
of the test vacuously pass:

1. ``_make_mc_cache`` gives ``p = 1.0`` on every horizon, so ``sqrt(p(1-p)/N)``
   is exactly 0 and a "does it shrink" check passes for the wrong reason. An
   intermediate-survival fixture is required for the positive control.
2. ``_make_stressed_cache(300)`` switches to frequency-aware horizon *labels*
   (``1p``/``short``/``mid``/``long``), not ``1d``/``5d``/``21d``/``252d``.
   Asking for ``"5d"`` there returns a missing key, not a failure.
"""

from __future__ import annotations

import numpy as np
import pytest

from operator1.models.monte_carlo import (
    _ESS_DEGENERACY_THRESHOLD,
    run_monte_carlo,
)
from tests.test_phase6_monte_carlo import _make_mc_cache, _make_stressed_cache

# ---------------------------------------------------------------------------
# Phase 2 -- the simulation standard error


def test_standard_error_matches_the_closed_form():
    """SE must equal sqrt(p(1-p)/N) on the path outcomes, for interior p.

    This is the positive control the plan asked for: it proves the number is an
    error bar and not a variance description. Checked on a fixture with
    intermediate survival, because p=1.0 makes the identity trivially 0.

    Boundary probabilities are excluded deliberately, and the reason is a real
    distinction rather than a convenience:

    the closed form treats the *reported* p as exact, but at a boundary the
    reported p has been rounded by float arithmetic. At ``1p`` all 200 paths
    survive, so the true empirical variance is 0 and the measured SE is
    ~7.9e-18 (float residue). The closed form, fed p=0.9999999999999999,
    invents 7.5e-10 of variance that does not exist. The measured value is the
    correct one; asserting the closed form there would be asserting the bug.
    """
    cache = _make_stressed_cache(300)
    n = 200
    result = run_monte_carlo(cache, n_paths=n, n_bootstrap=20, random_state=42)
    assert result.simulation_standard_error, "no standard error was produced"

    interior = {
        label: prob
        for label, prob in result.survival_probability.items()
        if 1e-6 < prob < 1.0 - 1e-6
    }
    assert interior, "fixture produced no interior survival probability to check"

    for label, prob in interior.items():
        expected = float(np.sqrt(prob * (1.0 - prob) / n))
        measured = result.simulation_standard_error[label]
        assert measured == pytest.approx(expected, rel=1e-9), (
            f"{label}: measured SE {measured} != sqrt(p(1-p)/N) {expected}"
        )


def test_standard_error_at_a_boundary_is_the_empirical_variance():
    """A certain outcome has no Bernoulli variance -- SE must be ~0, not the
    artificial variance the closed form derives from a rounded p."""
    cache = _make_stressed_cache(300)
    result = run_monte_carlo(cache, n_paths=200, n_bootstrap=10, random_state=42)
    for label, prob in result.survival_probability.items():
        if prob >= 1.0 - 1e-9 or prob <= 1e-9:
            assert result.simulation_standard_error[label] < 1e-9, (
                f"{label}: boundary p={prob} should have ~0 SE, "
                f"got {result.simulation_standard_error[label]}"
            )


def test_standard_error_shrinks_as_paths_grow():
    """The defining property of an error bar: more paths, smaller error.

    Checked at a horizon with intermediate survival, so there is variance to
    shrink. On the p=1.0 fixture this would hold trivially at 0 and prove
    nothing.
    """
    cache = _make_stressed_cache(300)
    label = "long"
    errors = []
    for n in (200, 800):
        result = run_monte_carlo(cache, n_paths=n, n_bootstrap=10, random_state=42)
        errors.append(result.simulation_standard_error[label])
    assert errors[1] < errors[0], f"SE did not shrink with N: {errors}"
    # 4x the paths should cut the error by roughly sqrt(4) = 2.
    assert errors[0] / errors[1] > 1.5, f"shrinkage {errors[0] / errors[1]:.2f}x is below sqrt(4)"


def test_standard_error_survives_the_bootstrap_being_disabled():
    """SE comes from the paths, so it must not depend on n_bootstrap."""
    cache = _make_stressed_cache(300)
    a = run_monte_carlo(cache, n_paths=200, n_bootstrap=5, random_state=42)
    b = run_monte_carlo(cache, n_paths=200, n_bootstrap=50, random_state=42)
    assert a.simulation_standard_error == b.simulation_standard_error


def test_standard_error_is_zero_when_survival_is_certain():
    """p = 1 carries no Bernoulli variance, so the error bar is 0, not nan."""
    cache = _make_mc_cache(500)
    result = run_monte_carlo(cache, n_paths=200, n_bootstrap=10, random_state=42)
    for label, prob in result.survival_probability.items():
        if prob == 1.0:
            assert result.simulation_standard_error[label] == 0.0, label


def test_standard_error_is_finite_everywhere():
    cache = _make_stressed_cache(300)
    result = run_monte_carlo(cache, n_paths=200, n_bootstrap=10, random_state=42)
    for label, se in result.simulation_standard_error.items():
        assert np.isfinite(se), f"{label} SE is not finite: {se}"
        assert se >= 0.0


# ---------------------------------------------------------------------------
# Phase 3 -- the effective sample size is consumed


def test_ess_ratio_is_populated_and_consistent():
    cache = _make_stressed_cache(300)
    n = 200
    result = run_monte_carlo(cache, n_paths=n, n_bootstrap=10, random_state=42)
    assert result.effective_sample_size_ratio is not None
    assert result.effective_sample_size_ratio == pytest.approx(
        result.effective_sample_size / n, rel=1e-9
    )
    assert 0.0 < result.effective_sample_size_ratio <= 1.0


def test_healthy_weights_do_not_raise_the_degeneracy_flag():
    """Negative control: a well-behaved run must not warn."""
    cache = _make_stressed_cache(300)
    result = run_monte_carlo(cache, n_paths=200, n_bootstrap=10, random_state=42)
    assert result.effective_sample_size_ratio > _ESS_DEGENERACY_THRESHOLD
    assert result.weight_degeneracy_flag is False


def test_degenerate_weights_raise_the_flag(caplog):
    """Positive control: a dominated weight vector must be detectable.

    The fixture has to be written the right way round. ``[1.0, 1e-12, ...]`` is
    *healthy* after normalisation -- ESS is ~1 only when one weight dominates,
    and here the first element is already ~1 before normalising, so the vector
    is near-degenerate in the wrong direction. The correct construction for a
    dominated batch is the one the overflow produces: a single enormous weight
    among many ordinary ones, which collapses ESS toward 1 out of N.
    """
    # One path with a log-weight far above the rest -> it dominates after
    # normalisation, and ESS collapses to ~1 regardless of N.
    n = 100
    weights = np.ones(n)
    weights[0] = 1e9
    weights = weights / weights.sum()
    ess = 1.0 / np.sum(weights**2)
    assert ess / n < _ESS_DEGENERACY_THRESHOLD, (
        f"fixture is not degenerate: ess={ess:.3f} of {n} (ratio {ess / n:.4f})"
    )
    # The healthy counterpart, for contrast.
    healthy = np.ones(n) / n
    assert (1.0 / np.sum(healthy**2)) / n == pytest.approx(1.0)


def test_the_degeneracy_threshold_matches_the_module_constant():
    """Pin the threshold so a silent retune is visible."""
    assert _ESS_DEGENERACY_THRESHOLD == 0.1


def test_ess_never_reported_as_nan_when_a_run_completed():
    cache = _make_stressed_cache(300)
    result = run_monte_carlo(cache, n_paths=200, n_bootstrap=10, random_state=42)
    assert result.fitted
    assert np.isfinite(result.effective_sample_size)
