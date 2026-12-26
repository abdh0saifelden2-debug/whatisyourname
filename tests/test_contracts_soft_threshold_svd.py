"""R347: hundred-and-twelfth contract -- `missing_data_estimator._soft_threshold_svd`,
the nuclear-norm soft-threshold step of the Soft-Impute matrix completion.

The docstring states the algorithm: "Apply soft-thresholded SVD for nuclear norm
minimization. Computes truncated SVD of M, soft-thresholds singular values, and
reconstructs." The body has two paths with the SAME threshold: the truncated `svds` path
(`rank = min(max_rank, min(M.shape) - 1)`) and the full-SVD fallback, both doing
`np.maximum(sigma - lam, 0)`.

Measured and pinned:

* the **shape is preserved** and the result is float64;
* **`lam` actually thresholds**: a large `lam` (100) drives the reconstruction to
  **exactly zero** (`max(abs) == 0.0`), while `lam = 0` keeps the truncated
  reconstruction;
* **the truncation is real**: for a 3x3 full-rank matrix the rank is capped at
  `min(max_rank, min(shape) - 1) = 2`, so `lam = 0` does NOT return `M` unchanged
  (measured `allclose(f(M, 0), M)` is False) -- that is the documented "truncated SVD";
* **the `rank < 1` guard returns `M` unchanged** (a 1x1 matrix has `min(shape) - 1 = 0`);
* `_SOFTIMPUTE_MAX_RANK` is **20**, so a wide matrix is capped at 20 components.

**The discriminating case is `lam`.** A body that reconstructed from the singular values
without the `max(sigma - lam, 0)` step still returns a matrix of the right shape and would
**ignore the regularization entirely** -- `lam=100` would give the same answer as `lam=0`.
The clause pins the zero for a large lambda.

NOT pinned here: `_run_matrix_completion`'s iteration loop and the MICE/GP methods, which
need LightGBM or sklearn and a real DataFrame.
"""

from __future__ import annotations

import numpy as np

from operator1.contracts import Contract, ContractViolation
from operator1.estimation.missing_data_estimator import (
    _SOFTIMPUTE_MAX_RANK,
    _soft_threshold_svd,
)

_M = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [7.0, 8.0, 10.0]])
_TALL = np.arange(1.0, 13.0).reshape(4, 3)
_ONE = np.array([[1.0]])


def _ensures_soft_threshold(args, _kwargs, result) -> bool:
    matrix = args[0]
    lam = args[1]
    max_rank = args[2] if len(args) > 2 else _SOFTIMPUTE_MAX_RANK
    if not isinstance(result, np.ndarray):
        return False
    # THE RULE: the shape is preserved
    if result.shape != matrix.shape:
        return False
    if not np.issubdtype(result.dtype, np.floating):
        return False
    rank = min(max_rank, min(matrix.shape) - 1)
    if rank < 1:
        # the guard: M is returned UNCHANGED
        return bool(np.array_equal(result, matrix))
    # THE RULE: the singular values are soft-thresholded by `lam`, so a lambda larger
    # than every singular value zeroes the reconstruction
    if lam >= float(np.linalg.svd(matrix.astype(float), compute_uv=False).max()):
        return bool(np.allclose(result, 0.0, atol=1e-9))
    return True


_SOFT_CASES = (
    (_M, 0.0),
    (_M, 1.0),
    (_M, 100.0),
    (_TALL, 0.0),
    (_TALL, 2.0),
    (_ONE, 1.0),
)

SOFT_THRESHOLD_CONTRACT = Contract(
    name="_soft_threshold_svd",
    requires=None,
    ensures=_ensures_soft_threshold,
    cases=_SOFT_CASES,
)


def test_the_soft_threshold_contract_holds():
    assert SOFT_THRESHOLD_CONTRACT.check(_soft_threshold_svd) == len(_SOFT_CASES)


def test_the_shape_and_dtype_are_preserved():
    got = _soft_threshold_svd(_M, 1.0)
    assert got.shape == _M.shape
    assert got.dtype == np.float64


def test_a_large_lambda_zeroes_the_reconstruction():
    """The discriminating rule: `lam` must reach the singular values."""
    got = _soft_threshold_svd(_M, 100.0)
    assert float(np.abs(got).max()) == 0.0, float(np.abs(got).max())


def test_the_truncation_is_real_so_lam_zero_is_not_the_original():
    got = _soft_threshold_svd(_M, 0.0)
    assert not np.allclose(got, _M), "the truncated SVD returned the full-rank matrix"
    # the truncation cap is min(max_rank, min(shape) - 1) = 2 for a 3x3
    assert _SOFTIMPUTE_MAX_RANK == 20
    assert np.linalg.matrix_rank(got) <= 2


def test_the_rank_guard_returns_the_matrix_unchanged():
    got = _soft_threshold_svd(_ONE, 1.0)
    assert np.array_equal(got, _ONE), "the 1x1 rank guard did not return M unchanged"


def test_a_larger_lambda_shrinks_the_reconstruction():
    small = _soft_threshold_svd(_M, 0.5)
    big = _soft_threshold_svd(_M, 5.0)
    assert float(np.abs(big).sum()) < float(np.abs(small).sum())


def test_the_contract_refuses_a_body_that_skips_the_soft_threshold():
    def no_threshold(M: np.ndarray, lam: float, max_rank: int = _SOFTIMPUTE_MAX_RANK):
        """The pre-contract shortcut: reconstruct from the singular values with no `lam`."""
        rank = min(max_rank, min(M.shape) - 1)
        if rank < 1:
            return M
        U, sigma, Vt = np.linalg.svd(M.astype(float), full_matrices=False)
        return U[:, :rank] @ np.diag(sigma[:rank]) @ Vt[:rank, :]

    try:
        SOFT_THRESHOLD_CONTRACT.check(no_threshold)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the threshold-free body.
        pass
    else:
        raise AssertionError("the clause accepted a body that ignores lambda")
    assert not _ensures_soft_threshold((_M, 100.0), {}, no_threshold(_M, 100.0)), (
        "the clause accepted a non-zero matrix for lambda 100"
    )
