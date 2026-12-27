"""Characterization tests for `_approx_entropy` — the O(n²)-dispatch defect (R28).

What was wrong
--------------
`_approx_entropy` computed the Chebyshev distance between every pair of templates with a
nested Python loop::

    for i in range(n_t):
        for j in range(n_t):
            if np.max(np.abs(templates[i] - templates[j])) <= r:
                counts[i] += 1

That is **one numpy call per pair**. Measured cost: ~94 ms at n=60, **~442 ms at n=126**. And
`compute_complexity_signals` calls it once per row in a rolling window with
`price_window=126`, so a 300-row frame spent **~2 minutes** in this one function — which made
`test_feature_steps.py::test_ordered_steps_returns_the_order_and_is_runnable` look like a hang.

It was pre-existing: reverting the unrelated `processor.py` change still timed out.

What these tests pin
--------------------
1. **Equivalence.** The vectorised form must produce the same number as the nested-loop form
   for the same input. Without this, a speed fix could silently change a model's output.
2. **The closed-form cases.** A perfectly regular series has near-zero approximate entropy and
   a strongly random one is higher — so the function still measures what it claims.
3. **The cost bound.** The vectorised form must stay under a generous ceiling at the production
   window size, so the quadratic-dispatch regression cannot return unnoticed.

The reference implementation is kept here on purpose: it is the oracle, and it is the code that
was there before. Removing it would leave the equivalence test comparing the function to
itself.
"""

from __future__ import annotations

import time

import numpy as np
import pytest

from operator1.features.complexity_signals import _approx_entropy


def _reference_approx_entropy(x: np.ndarray, order: int = 2, r: float | None = None) -> float:
    """The pre-fix nested-loop implementation, kept as the oracle.

    Deliberately slow. It is the definition of the value, and the vectorised implementation is
    checked against it rather than against a remembered constant.
    """
    x = np.asarray(x, dtype=float)
    if np.isnan(x).any() or len(x) < 10:
        return float("nan")
    if r is None:
        r = 0.2 * np.std(x)
    if r < 1e-12:
        return float("nan")
    n = len(x)

    def _phi(m: int) -> float:
        templates = np.array([x[i : i + m] for i in range(n - m + 1)])
        n_t = len(templates)
        counts = np.zeros(n_t)
        for i in range(n_t):
            for j in range(n_t):
                if np.max(np.abs(templates[i] - templates[j])) <= r:
                    counts[i] += 1
        counts = np.maximum(counts, 1)
        return float(np.mean(np.log(counts / n_t)))

    return abs(_phi(order) - _phi(order + 1))


@pytest.mark.parametrize("n", [20, 60, 126])
def test_vectorised_matches_the_nested_loop_reference(n: int) -> None:
    """Same number, both implementations — the whole point of a speed-only change.

    Falsified if a future edit changes the arithmetic (a different norm, a dropped self-match,
    an off-by-one in the template count).
    """
    rng = np.random.default_rng(0)
    x = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    assert np.isclose(_approx_entropy(x, order=2), _reference_approx_entropy(x, order=2)), (
        f"vectorised and reference disagree at n={n}: this is no longer a speed-only change"
    )


def test_matches_the_reference_across_orders_and_radii() -> None:
    """Equivalence is not specific to `order=2` or the default radius."""
    rng = np.random.default_rng(3)
    x = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, 80)))
    for order in (1, 2, 3):
        for r in (None, 0.1, 0.5):
            got = _approx_entropy(x, order=order, r=r)
            want = _reference_approx_entropy(x, order=order, r=r)
            assert np.isclose(got, want), f"order={order} r={r}: {got} vs {want}"


def test_a_regular_series_has_lower_entropy_than_a_random_one() -> None:
    """The function must still measure predictability, not merely return a finite number.

    A pure ramp is trivially predictable; a random walk is not. If the fix broke the statistic,
    these would collapse or invert.
    """
    ramp = np.linspace(100, 200, 120)
    rng = np.random.default_rng(1)
    walk = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, 120)))
    assert _approx_entropy(ramp) < _approx_entropy(walk)


def test_degenerate_inputs_return_nan_not_a_crash() -> None:
    """Short series, NaNs, and a flat line are all "cannot measure", not exceptions."""
    assert np.isnan(_approx_entropy(np.array([1.0, 2.0, 3.0])))
    assert np.isnan(_approx_entropy(np.array([1.0] * 30)))
    assert np.isnan(_approx_entropy(np.array([np.nan] * 30)))
    assert np.isnan(_approx_entropy(np.array([1.0, np.nan] * 20)))


def test_cost_at_the_production_window_is_bounded() -> None:
    """A generous ceiling at `price_window=126`, so the quadratic dispatch cannot return.

    The old form took ~442 ms for ONE call at this size; the vectorised form takes ~3 ms. The
    ceiling is set well above the new cost and well below the old, so it fails on a regression
    without being flaky on a slow machine.
    """
    rng = np.random.default_rng(5)
    x = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 126)))

    # warm the numpy path so the measurement is not first-call overhead
    _approx_entropy(x)

    start = time.perf_counter()
    _approx_entropy(x)
    elapsed_ms = (time.perf_counter() - start) * 1000

    assert elapsed_ms < 100, (
        f"_approx_entropy took {elapsed_ms:.1f} ms at n=126; the nested-loop form took ~442 ms "
        "and the vectorised form ~3 ms, so this indicates the quadratic dispatch is back (R28)"
    )
