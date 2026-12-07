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
    _NO_INPUT_MODELS,
    _SERIES_MODELS,
    DEFAULT_SEED,
    SEED_SENSITIVE,
    SLOW,
    STATEFUL,
    is_seed_sensitive,
    model_inputs,
    oracle,
    probe,
)

# The full probeable set. Kept here so a model removed from the registry fails
# loudly rather than silently dropping out of coverage.
PROBEABLE = sorted(_SERIES_MODELS | _CACHE_MODELS | _NO_INPUT_MODELS)

# SLOW now comes from operator1.model_probe so the CLI and the tests cannot
# drift apart on which models take minutes.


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

    One qualification, learned from running this on both machines: for a model
    that *fell back* the measurement describes the fallback, not the model. The
    transformer is the concrete case -- seed-sensitive when torch is present
    (torch.manual_seed), deterministic tree/linear when it is not. Asserting a
    single global answer would make the test environment-dependent, so the
    sensitivity claim is only checked when the real model actually ran.
    """
    from operator1.model_probe import used_fallback

    a = oracle(probe(name, seed=1111))
    b = oracle(probe(name, seed=2222))
    differs = a != b

    fell_back = bool(used_fallback(probe(name, seed=1111), expected_name=name))
    if fell_back and is_seed_sensitive(name):
        pytest.skip(
            f"{name} fell back in this environment, so its seed sensitivity is "
            f"the fallback's, not the model's"
        )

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


def test_stateful_models_are_a_subset_of_probeable() -> None:
    """The statefulness table cannot name a model the harness cannot run."""
    unknown = STATEFUL - set(PROBEABLE)
    assert not unknown, f"STATEFUL names unprobeable models: {sorted(unknown)}"


def test_stateful_and_seed_sensitive_are_disjoint() -> None:
    """State and randomness are different failure modes with different fixes.

    A model that is seed-sensitive draws random numbers; a stateful one carries
    a value forward. Conflating them would send a reader looking for the wrong
    thing, so a name may not appear in both tables.
    """
    both = STATEFUL & SEED_SENSITIVE
    assert not both, f"models listed as both stateful and random: {sorted(both)}"


def test_pid_is_stateful_by_design_not_random() -> None:
    """A PID bank accumulates its integral term; that is the intended behaviour.

    probe() builds a fresh bank each call, so its result is reproducible. This
    test pins both halves: reproducible through probe(), and deliberately
    ramping when one bank is fed the same error repeatedly. If the ramp ever
    disappears, the controller stopped integrating and that is a real change.
    """
    from operator1.models.pid_controller import PIDController, compute_pid_adjustment

    assert oracle(probe("compute_pid_adjustment")) == oracle(probe("compute_pid_adjustment"))

    bank = {v: PIDController(variable=v) for v in ("close",)}
    multipliers = [
        compute_pid_adjustment(bank, {"close": 0.2}).mean_multiplier for _ in range(5)
    ]
    assert multipliers == sorted(multipliers), "integral term should accumulate, not oscillate"
    assert multipliers[-1] > multipliers[0], "constant error should ramp the multiplier"


def test_no_input_models_need_no_data() -> None:
    """Models that build their own inputs accept data=None."""
    for name in sorted(_NO_INPUT_MODELS):
        assert probe(name) is not None, f"{name} returned None without input"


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


# ---------------------------------------------------------------------------
# Where the dependencies live
#
# fit_lstm and fit_transformer need torch, which the laptop does not have. They
# silently degrade to a tree/linear estimator and return a normal-looking
# result. Reporting that as "ok" is a false pass -- the model was never
# exercised -- and it would hide exactly the gap Kaggle exists to close.
# ---------------------------------------------------------------------------


def test_used_fallback_detects_the_torch_degradation():
    """A fallback result must be distinguishable from a real one."""
    from operator1.model_probe import used_fallback

    result = probe("fit_transformer")
    reason = used_fallback(result)
    # Without torch this is a fallback; with torch it is a real run.
    import importlib.util

    if importlib.util.find_spec("torch") is None:
        assert reason, "torch-less transformer run reported as a real result"
    else:
        assert reason == "", "a genuine transformer run was flagged as a fallback"


def test_used_fallback_is_empty_for_a_genuine_model():
    """Models that always run for real must not be flagged."""
    from operator1.model_probe import used_fallback

    assert used_fallback(probe("fit_ets")) == ""
    assert used_fallback(probe("fit_kalman")) == ""


def test_registry_includes_the_models_that_need_torch():
    """The torch models are registered even though the laptop cannot run them.

    Omitting them would make the registry quietly describe only what the laptop
    can do, which is the opposite of the point.
    """
    assert "fit_lstm" in PROBEABLE
    assert "fit_transformer" in PROBEABLE
    assert "fit_lstm" in SLOW
    assert "fit_transformer" in SLOW


def test_slow_models_are_still_registered():
    """SLOW is a scheduling hint for the CLI, not an exclusion list."""
    assert SLOW.issubset(set(PROBEABLE)), (
        f"SLOW names models outside the registry: {sorted(SLOW - set(PROBEABLE))}"
    )


def test_fallback_detection_does_not_flag_healthy_models():
    """A false fallback is as bad as a missed one: it hides real results.

    The first version also treated ``fitted is False`` as a fallback, but
    ModelMetrics.fitted defaults to False and only three call sites ever set it
    True. A live Kaggle run therefore reported eight healthy models (fit_ets,
    fit_kalman, fit_garch, fit_particle_filter, ...) as "skipped" purely because
    their metrics had the default flag.
    """
    from operator1.model_probe import used_fallback

    for name in ("fit_ets", "fit_kalman", "fit_garch", "fit_particle_filter", "fit_baseline"):
        assert used_fallback(probe(name), expected_name=name) == "", (
            f"{name} wrongly reported as a fallback"
        )


def test_fallback_detection_still_catches_the_torch_models_without_torch():
    """Narrowing the detector must not lose the case it exists for."""
    import importlib.util

    from operator1.model_probe import used_fallback

    if importlib.util.find_spec("torch") is not None:
        pytest.skip("torch installed; the fallback path cannot be exercised here")

    assert used_fallback(probe("fit_transformer"), expected_name="fit_transformer")
    # fit_lstm degrades to model_name "gradient_boosting" with error=None, so it
    # is only detectable by comparing against the expected name.
    reason = used_fallback(probe("fit_lstm"), expected_name="fit_lstm")
    assert reason and "gradient_boosting" in reason, reason


# ---------------------------------------------------------------------------
# The probe must feed each model the input its signature asks for.
#
# fit_lstm and fit_transformer take a plain series (np.ndarray), not a cache.
# They were first registered as cache models, so the probe handed them a
# DataFrame and float(np.std(frame)) raised
# "cannot convert the series to <class 'float'>". The models therefore fell back
# to tree/linear on Kaggle *with torch installed*, and the probe reported a SKIP
# that looked like a model problem. It was a harness problem -- found only by
# reading a traceback from the remote run.
# ---------------------------------------------------------------------------


def test_series_taking_models_are_not_registered_as_cache_models():
    for name in ("fit_lstm", "fit_transformer", "fit_ets", "fit_kalman"):
        assert name in _SERIES_MODELS, f"{name} should take a series"
        assert name not in _CACHE_MODELS, f"{name} must not be fed a cache"


def test_model_inputs_returns_an_array_for_series_models():
    import numpy as np

    for name in ("fit_lstm", "fit_transformer"):
        data = model_inputs(name)
        assert isinstance(data, np.ndarray), f"{name} got {type(data).__name__}, expected ndarray"


def test_linear_fallback_accepts_a_pandas_series():
    """The fallback must not fail on the input shape a caller actually passes.

    _fit_linear_fallback called .reshape() on the input, which a Series lacks,
    so the fallback failed as well as the model it was replacing.
    """
    import numpy as np
    import pandas as pd

    from operator1.models.forecasting import _fit_linear_fallback

    arr = 100 + np.cumsum(np.random.RandomState(0).randn(80) * 0.5)
    for data in (arr, pd.Series(arr)):
        forecasts, metrics = _fit_linear_fallback(data, 5, 21, 42)
        assert metrics.error is None, f"{type(data).__name__}: {metrics.error}"
        assert forecasts is not None
