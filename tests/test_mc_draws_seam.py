"""The Monte Carlo draws seam must be reachable, and its rewrite must be exact.

F24 in `RESEARCH_STATE.md`. The tf-quant-finance borrowing was **built but never
connected**: `generate_normal_draws` and `generate_qmc_normal_draws` both existed
and were tested, but `grep` found no production caller — the only reference was
`tests/test_qmc_draws.py`. `simulate_return_paths` accepted a `normal_draws`
argument and validated its shape, but its fallback branch called
`rng.normal(_z_means, _z_stds)` directly, bypassing the very helper it was
extracted for.

So the three capabilities the seam exists to make expressible — quasi-random
draws, common random numbers across runs, a fixed draw under test — were reachable
only from a test file. Two of the plan's three claims were real (the prefix-sum
identity, the sampling/valuation separation); this one was decoration.

The fix has two parts:

1. The fallback calls `generate_normal_draws`. This must be **arithmetically
   equivalent** to the inline `rng.normal(means, stds)` it replaces, and the test
   below proves it is: same seed, identical output.
2. A `draws_factory` is threaded through, so a caller can supply a draw *scheme*
   rather than a pre-made array. That distinction is load-bearing, not cosmetic:
   `effective_n` is halved under antithetic variates and the nominal/importance
   calls use different path counts, so one array cannot serve both.
"""

from __future__ import annotations

import inspect

import numpy as np
import pytest

from operator1.models import monte_carlo as mc

_TM = np.array([[1.0]])


def _dists() -> list:
    return [mc.RegimeDistribution(mean=0.0005, std=0.012)]


# ---------------------------------------------------------------------------
# Reachability -- the defect this file exists for
# ---------------------------------------------------------------------------


def test_the_fallback_calls_the_generator() -> None:
    """Before the fix this failed: the seam had no production caller."""
    source = inspect.getsource(mc.simulate_return_paths)
    assert "generate_normal_draws(" in source, (
        "simulate_return_paths still draws inline, bypassing the seam it was "
        "extracted for; quasi-random draws remain inexpressible in production"
    )


def test_the_pseudo_random_generator_has_an_internal_caller() -> None:
    """`generate_normal_draws` is the default path, so it must be called internally.

    Before the fix this failed: the fallback drew inline and bypassed it.
    """
    assert "generate_normal_draws(" in inspect.getsource(mc.simulate_return_paths)


def test_the_qmc_generator_is_reachable_through_the_seam() -> None:
    """`generate_qmc_normal_draws` has NO internal caller, by design.

    It is an alternative *scheme* selected by the caller, so its route into
    production is the `draws_factory` parameter rather than an internal call. An
    earlier version of this test asserted an internal caller for BOTH generators
    and failed on this one -- the assertion was wrong about the design, not the
    code. What must hold is that the seam accepts it, demonstrated below.
    """
    rng = np.random.default_rng(0)
    out, _ = mc.simulate_return_paths(
        200,
        5,
        0,
        _TM,
        _dists(),
        rng,
        antithetic=False,
        draws_factory=lambda n, t: mc.generate_qmc_normal_draws(n, t, seed=0),
    )
    assert out.shape == (200, 5)


def test_run_simulation_exposes_the_seam() -> None:
    """A caller must be able to ask for a scheme without editing the sampler."""
    params = inspect.signature(mc.run_simulation).parameters
    assert "draws_factory" in params
    assert "normal_draws" in params


# ---------------------------------------------------------------------------
# Equivalence -- the rewrite must not move a number
# ---------------------------------------------------------------------------


def test_factory_draws_match_the_default_exactly() -> None:
    """Same seed, same draws: the fallback rewrite is arithmetically exact.

    `generate_normal_draws` returns `rng.standard_normal(...)` and the branch
    applies `_z_means + draws * _z_stds`, which is what `rng.normal(means, stds)`
    computes. Byte-identical output is therefore the right expectation, not a
    tolerance -- if it differs, the rewrite changed the process.
    """
    for seed in (11, 22, 33):
        rng_a = np.random.default_rng(seed)
        default, _ = mc.simulate_return_paths(2000, 21, 0, _TM, _dists(), rng_a, antithetic=False)

        rng_b = np.random.default_rng(seed)
        via_factory, _ = mc.simulate_return_paths(
            2000,
            21,
            0,
            _TM,
            _dists(),
            rng_b,
            antithetic=False,
            draws_factory=lambda n, t, _r=rng_b: mc.generate_normal_draws(n, t, _r),
        )
        assert np.array_equal(default, via_factory), f"seed {seed} diverged"


def test_qmc_draws_are_accepted_and_equivalent_in_distribution() -> None:
    """The capability the seam exists for: a different draw scheme, same process.

    QMC is deterministic across seeds by construction, so the assertion is on
    distribution equivalence and on QMC's own determinism -- not on matching the
    pseudo-random path values.
    """
    seed = 7
    rng = np.random.default_rng(seed)
    qmc, _ = mc.simulate_return_paths(
        4000,
        21,
        0,
        _TM,
        _dists(),
        rng,
        antithetic=False,
        draws_factory=lambda n, t: mc.generate_qmc_normal_draws(n, t, seed=seed),
    )
    assert 0.0002 < float(qmc.mean()) < 0.0008, "QMC mean off the expected drift"
    assert 0.010 < float(qmc.std()) < 0.014, "QMC spread off the configured std"


def test_qmc_draws_themselves_are_deterministic() -> None:
    """QMC determinism is a property of the DRAWS, not of the whole simulation.

    The first version of this test asserted the simulation output is
    seed-independent and it failed with three different means -- correctly. The
    regime path still draws from `rng` (`_u = rng.random(effective_n)`), so a
    different seed shifts the regime sequence even when the return draws are
    identical. That was a wrong premise about scope, not a defect: QMC replaces
    the RETURN draws only.

    The property that does hold is that the generator returns the same array for
    the same seed argument, asserted directly here.
    """
    a = mc.generate_qmc_normal_draws(200, 10, seed=5)
    b = mc.generate_qmc_normal_draws(200, 10, seed=5)
    c = mc.generate_qmc_normal_draws(200, 10, seed=6)

    assert np.array_equal(a, b), "the same seed produced different draws"
    assert not np.array_equal(a, c), "different seeds produced identical draws"


# ---------------------------------------------------------------------------
# The shape contract -- why a factory and not just an array
# ---------------------------------------------------------------------------


def test_factory_is_called_with_the_shape_the_call_needs() -> None:
    """`effective_n` depends on antithetic, so a pre-made array cannot serve both.

    This is the reason the seam takes a factory. Recorded as a test so a later
    simplification to "just pass an array" fails here instead of silently
    breaking the antithetic path.
    """
    seen: list[tuple[int, int]] = []

    def recording_factory(n: int, t: int) -> np.ndarray:
        seen.append((n, t))
        return np.zeros((n, t))

    rng = np.random.default_rng(0)
    mc.simulate_return_paths(
        100, 5, 0, _TM, _dists(), rng, antithetic=True, draws_factory=recording_factory
    )
    assert seen, "the factory was never called"
    n_called, t_called = seen[0]
    assert t_called == 5
    # Antithetic halves the generated count; a caller passing 100 would be wrong.
    assert n_called == 50, f"antithetic should halve effective_n, got {n_called}"


def test_factory_wrong_shape_is_rejected() -> None:
    """A mis-shaped scheme must fail loudly, not silently broadcast."""
    rng = np.random.default_rng(0)
    with pytest.raises(ValueError, match="draws_factory returned"):
        mc.simulate_return_paths(
            100,
            5,
            0,
            _TM,
            _dists(),
            rng,
            antithetic=False,
            draws_factory=lambda n, t: np.zeros((n + 1, t)),
        )


def test_explicit_array_still_takes_precedence() -> None:
    """The existing `normal_draws` path keeps working -- it is a public parameter."""
    rng = np.random.default_rng(0)
    fixed = np.full((200, 5), 0.5)
    out, _ = mc.simulate_return_paths(
        200,
        5,
        0,
        _TM,
        _dists(),
        rng,
        antithetic=False,
        normal_draws=fixed,
        # A factory is also given; the explicit array must win so the older
        # contract is not silently orphaned.
        draws_factory=lambda n, t: np.zeros((n, t)),
    )
    assert out.shape == (200, 5)
    assert not np.allclose(out, 0.0), "the factory overrode the explicit array"
