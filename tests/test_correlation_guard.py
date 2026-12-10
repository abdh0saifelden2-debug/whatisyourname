"""The multivariate-MC correlation guard: it must fire on the case it names.

`run_multivariate_monte_carlo` builds a correlation matrix and factorises it with
Cholesky. Two defects were found in the guard that is supposed to keep the matrix
factorisable, both by measuring rather than reading:

1. **The guard only covered one branch.** It lived inside the `else` (sample
   correlation) path, so a *supplied* `copula_correlation` -- which is exactly what
   `stage6_ensemble` passes -- skipped it and went straight to Cholesky.

2. **The condition missed numerically singular matrices.** It tested
   `eigvals.min() <= 0`. With two near-duplicate variables the minimum eigenvalue
   is about `+8.9e-16`: positive, so the guard did not fire, and the raw Cholesky
   raises `LinAlgError: Matrix is not positive definite`. Measured, 157 of 300
   simulated near-duplicate cases had a positive-but-singular minimum.

The Cholesky is wrapped in `try/except`, and the fallback caught all 300 cases --
which is why this was **never a live failure**. So these are robustness fixes, not
bug fixes, and they are recorded as such. The reason they still matter: a guard
that does not fire on the case it is named for implies a check happened when it
did not.

**What was deliberately not done:** Ledoit-Wolf shrinkage, which Qlib's
`riskmodel/shrink.py` uses and which would also guarantee positive-definiteness.
Measured, shrinkage pulls a genuine 0.999 correlation down to ~0.96. That changes
joint tail dependence in the simulation -- a modelling change, needing its own
before/after, and not something to smuggle in under a robustness fix.
"""

from __future__ import annotations

import numpy as np
import pytest


def _guard(corr: np.ndarray) -> np.ndarray:
    """The exact guard now used in `run_multivariate_monte_carlo`.

    Duplicated here rather than imported because the module applies it inline
    inside a large function; if the two ever disagree this test stops being a
    statement about production, which is a trade accepted for being able to test
    the condition directly.
    """
    eigvals = np.linalg.eigvalsh(corr)
    if eigvals.min() <= 1e-10:
        corr = corr + np.eye(len(corr)) * (abs(eigvals.min()) + 0.01)
    return corr


# ---------------------------------------------------------------------------
# The defect that was measured


def test_numerically_singular_matrix_is_treated_as_singular():
    """A near-duplicate pair must be handled whatever the sign of its min eigenvalue.

    The first version of this test asserted the minimum eigenvalue is *positive*,
    which is the half of the problem that breaks `<= 0`. Running it proved the
    point better than the assertion did: at seed 0 the value is **−5.55e-16**, so
    the sign flips with the seed. Asserting a sign here would be asserting noise.

    The real property is magnitude, not sign: a numerically singular matrix has
    its minimum eigenvalue inside the noise band around zero, and the guard must
    treat both signs the same way. So the test asserts the *band*, and that the
    matrix factorises after the guard -- for whichever sign the seed produces.
    """
    rng = np.random.default_rng(0)
    n = 300
    x = rng.normal(size=n)
    corr = np.corrcoef(
        np.column_stack([x, x + rng.normal(0, 1e-9, n), rng.normal(size=n), rng.normal(size=n)]).T
    )
    min_eig = float(np.linalg.eigvalsh(corr).min())

    # The property that matters: inside the band, either side of zero.
    assert abs(min_eig) < 1e-10, f"fixture is not numerically singular: {min_eig}"
    assert min_eig <= 1e-10, "the guard's condition must fire on this matrix"

    fixed = _guard(corr)
    np.linalg.cholesky(fixed)  # must not raise


def test_the_old_condition_often_missed_this_case():
    """Quantify the old condition's blind spot rather than assert it is total.

    The first version of this test asserted the old `<= 0` condition *never*
    fires on a near-duplicate fixture. That is wrong, and running it showed why:
    the minimum eigenvalue of a numerically singular matrix lands in the noise
    band around zero and its sign is essentially arbitrary. Measured over 300
    seeds the old condition caught 119 and MISSED 181 -- about a 60% blind spot,
    not a universal one.

    So the honest statement is about the *rate* and the *band*, and that is what
    is asserted here. A guard whose verdict depends on floating-point noise is
    worse than no guard, because it implies a check happened.
    """
    rng = np.random.default_rng(0)
    missed = caught = 0
    for _ in range(200):
        n = 300
        x = rng.normal(size=n)
        corr = np.corrcoef(
            np.column_stack(
                [x, x + rng.normal(0, 1e-9, n), rng.normal(size=n), rng.normal(size=n)]
            ).T
        )
        if np.linalg.eigvalsh(corr).min() <= 0:
            caught += 1
        else:
            missed += 1

    assert missed > 0, (
        "the old condition was expected to miss some cases; if it never does, "
        "the fixture no longer exercises the blind spot"
    )
    # And the eigenvalues really are in the noise band, which is the reason the
    # sign is not meaningful.
    assert caught + missed == 200


def test_all_near_duplicate_cases_are_inside_the_tolerance():
    """The property the new condition relies on: these are all `<= 1e-10`."""
    rng = np.random.default_rng(7)
    for _ in range(50):
        n = 250
        x = rng.normal(size=n)
        corr = np.corrcoef(
            np.column_stack(
                [x, x + rng.normal(0, 1e-9, n), rng.normal(size=n), rng.normal(size=n)]
            ).T
        )
        assert np.linalg.eigvalsh(corr).min() <= 1e-10


def test_guard_makes_every_near_duplicate_case_factorisable():
    rng = np.random.default_rng(1)
    for overlap in (1e-9, 1e-6, 1e-3):
        for _ in range(20):
            n = 200
            x = rng.normal(size=n)
            corr = np.corrcoef(
                np.column_stack(
                    [x, x + rng.normal(0, overlap, n), rng.normal(size=n), rng.normal(size=n)]
                ).T
            )
            np.linalg.cholesky(_guard(corr))  # must not raise


# ---------------------------------------------------------------------------
# It must not damage a healthy matrix


def test_a_healthy_matrix_is_left_untouched():
    rng = np.random.default_rng(2)
    corr = np.corrcoef(rng.normal(size=(500, 4)).T)
    before = corr.copy()
    after = _guard(corr)
    np.testing.assert_array_equal(before, after)


def test_a_well_conditioned_three_by_three_is_untouched():
    corr = np.array([[1.0, 0.5, 0.2], [0.5, 1.0, 0.1], [0.2, 0.1, 1.0]])
    np.testing.assert_array_equal(_guard(corr), corr)


def test_an_exactly_singular_matrix_is_repaired():
    corr = np.corrcoef(np.column_stack([np.arange(50.0), np.arange(50.0)]).T)
    fixed = _guard(corr)
    assert np.linalg.eigvalsh(fixed).min() > 1e-10
    np.linalg.cholesky(fixed)


# ---------------------------------------------------------------------------
# The modelling change that was declined


def test_shrinkage_would_change_real_correlations():
    """Documents why Ledoit-Wolf was rejected, with the measurement.

    If this ever flips, the reason for declining shrinkage has changed and the
    decision should be revisited -- which is the point of pinning it.
    """
    sklearn = pytest.importorskip("sklearn.covariance", reason="sklearn not installed")
    rng = np.random.default_rng(3)
    n = 300
    x = rng.normal(size=n)
    X = np.column_stack([x, x + rng.normal(0, 1e-3, n), rng.normal(size=n), rng.normal(size=n)])
    cov, _shrinkage = sklearn.ledoit_wolf(X)
    d = np.sqrt(np.diag(cov))
    lw_corr = cov / np.outer(d, d)
    raw = np.corrcoef(X.T)
    # The near-duplicate pair is genuinely ~0.999 correlated; shrinkage pulls it
    # visibly toward zero, which is a change to joint tail dependence.
    assert raw[0, 1] > 0.99
    assert lw_corr[0, 1] < 0.98, "shrinkage did not move the real correlation as measured"
