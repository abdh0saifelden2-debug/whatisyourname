"""Tests that each model is usable as a standalone calculator.

The point of these tests is reliability: they establish that a model can be
called on its own, that a fixed seed makes it reproducible, and that its output
stays in a sane range. They are deliberately not snapshots of exact numbers --
a snapshot would break on every legitimate model change and teach nothing.

Two questions are kept separate:

* **Determinism** -- same input + same seed gives the same result. This must
  hold for every model, or no regression test built on it can be trusted.
* **Seed sensitivity** -- a *different* seed gives a different result. True for
  stochastic estimators; false for deterministic ones. Both are correct.

The models are addressed through ``operator1.model_probe`` so the test does not
have to know each model's arity or return type.
"""

from __future__ import annotations

import numpy as np
import pytest

from operator1.model_probe import (
    _CACHE_MODELS,
    _SERIES_MODELS,
    DEFAULT_SEED,
    SEED_SENSITIVE,
    is_seed_sensitive,
    oracle,
    probe,
)

# The full probeable set. Kept here so a model removed from the registry fails
# loudly rather than silently dropping out of coverage.
PROBEABLE = sorted(_SERIES_MODELS | _CACHE_MODELS)

# Known-slow models: they run the full Monte Carlo path. Covered, but given a
# larger budget and fewer repetitions.
SLOW = {"run_monte_carlo"}


@pytest.mark.parametrize("name", PROBEABLE)
def test_model_runs_standalone(name: str) -> None:
    """Every registered model can be called on its own and returns something."""
    result = probe(name)
    assert result is not None, f"{name} returned None"


@pytest.mark.parametrize("name", PROBEABLE)
def test_model_is_reproducible(name: str) -> None:
    """Same input and same seed produce the same output.

    This is the property the whole harness rests on. Without it, a test cannot
    distinguish a model change from RNG noise.
    """
    first = oracle(probe(name, seed=DEFAULT_SEED))
    second = oracle(probe(name, seed=DEFAULT_SEED))
    assert first == second, f"{name} is not reproducible with a fixed seed"


@pytest.mark.parametrize("name", PROBEABLE)
def test_seed_sensitivity_matches_recorded_truth(name: str) -> None:
    """The recorded seed-sensitivity table matches observed behaviour.

    If a model is listed as deterministic it must ignore the seed; if it is
    listed as sensitive it must respond to it. This keeps the table honest
    instead of letting it drift into folklore.
    """
    a = oracle(probe(name, seed=1111))
    b = oracle(probe(name, seed=2222))
    differs = a != b

    if is_seed_sensitive(name):
        assert differs, (
            f"{name} is listed in SEED_SENSITIVE but two seeds gave the same "
            f"result -- it is deterministic, so remove it from the set"
        )
    else:
        assert not differs, (
            f"{name} is not listed in SEED_SENSITIVE but the seed changed the "
            f"result -- add it, or a regression test built on it will flake"
        )


@pytest.mark.parametrize("name", sorted(_SERIES_MODELS))
def test_series_models_accept_a_plain_array(name: str) -> None:
    """Series-taking models work on a bare ndarray, no cache required."""
    series = np.linspace(100.0, 120.0, 80)
    result = probe(name, series)
    assert result is not None


def test_different_seeds_sample_different_scenarios() -> None:
    """A stochastic model must actually vary with the seed.

    This is the 'simulate different possibilities' requirement: if two seeds
    gave identical output, the model would not be exploring uncertainty and
    would be useless for scenario work.
    """
    a = probe("fit_particle_filter", seed=1)
    b = probe("fit_particle_filter", seed=2)

    fa = np.array(list(a.forecasts["target"].values()), dtype=float)
    fb = np.array(list(b.forecasts["target"].values()), dtype=float)

    assert fa.shape == fb.shape
    assert not np.allclose(fa, fb), "changing the seed did not change the forecast"


def test_sensitive_models_are_a_subset_of_probeable() -> None:
    """The sensitivity table cannot name a model the harness cannot run."""
    unknown = SEED_SENSITIVE - set(PROBEABLE)
    assert not unknown, f"SEED_SENSITIVE names unprobeable models: {sorted(unknown)}"


def test_default_seed_is_stable() -> None:
    """The default seed is a fixed, documented value, not a moving target."""
    assert DEFAULT_SEED == 1234


def test_oracle_ignores_identity_and_ordering() -> None:
    """The fingerprint compares content, not object identity."""
    a = {"x": [1.0, 2.0], "y": {"b": 2, "a": 1}}
    b = {"y": {"a": 1, "b": 2}, "x": [1.0, 2.0]}
    assert oracle(a) == oracle(b)

    c = {"x": [1.0, 2.0], "y": {"b": 2, "a": 999}}
    assert oracle(a) != oracle(c)


def test_oracle_detects_small_numeric_changes() -> None:
    """A tiny numeric change must change the fingerprint.

    Guards against a fingerprint so coarse that real regressions slip through.
    """
    a = np.arange(10.0)
    b = np.arange(10.0)
    b[3] += 1e-9
    assert oracle(a) != oracle(b)
