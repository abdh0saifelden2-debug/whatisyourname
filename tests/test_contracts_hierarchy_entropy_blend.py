"""R444: two-hundred-and-thirty-sixth contract -- `analysis.hierarchy_weights.
_entropy_blend_weights`, the Jaynes (1957) blend of regime-default tier weights
with histogram-entropy-derived weights.

The body:

1. `forward_pass_errors` None or empty -> **`base_weights` unchanged**;
2. per tier `tier{i}`: fewer than 10 errors -> **neutral entropy 1.0**;
   otherwise non-finite values are dropped and if fewer than 10 remain -> 1.0;
   `np.histogram(arr, bins=min(20, len(arr)//3), density=True)`; fewer than 2
   non-zero bins -> 1.0; else `-sum(p * log2(p + 1e-15))` after normalising the
   histogram;
3. `total_entropy < 1e-10` -> `base_weights`; else `entropy_weights = e/total`;
4. blend per tier `shift = (1 - alpha) * (ew - bw)`, **shift clamped to
   [-0.10, 0.10]**, `blended = bw + shift`; renormalise to sum 1.0 when the sum
   > 1e-10.

Measured and pinned (base [0.4, 0.3, 0.15, 0.1, 0.05], seed 31):

* None and `{}` -> base unchanged;
* **all tiers short (<10 errors) -> all neutral entropy 1.0 -> [0.34, 0.27,
  0.165, 0.13, 0.095]** (the entropy weights are all 1/5 = 0.2, so the shift is
  `0.3 * (0.2 - bw)` and the sum still normalises to 1.0);
* non-finite-only errors -> the same all-neutral result;
* the blended case (5 seeded normal error sets of scales 1, 3, 0.5, 2, 0.2) ->
  [0.342264, 0.270911, 0.169112, 0.128989, 0.088724] (sum 1.0);
* **alpha=1.0 -> exactly the base** (the shift is `(1-alpha) = 0`); alpha=0.0 ->
  the entropy-dominated [0.282122, 0.190935, 0.20097, 0.184913, 0.141061];
  alpha=0.5 -> [0.303774, 0.251518, 0.181853, 0.148316, 0.11454];
* one tier short (tier5 3 errors, others 80) -> neutral tier5 [0.351279,
  0.279729, 0.178393, 0.13753, 0.05307].

**Discriminating cases:** the passthrough, the all-neutral [0.34 ...] vector,
the seeded blend values, the alpha=1.0 identity, and the partial-neutral tier.

NOT pinned here: `compute_hierarchy_weights` (the frame-level wrapper).
"""

from __future__ import annotations

import numpy as np

from operator1.analysis.hierarchy_weights import _entropy_blend_weights
from operator1.contracts import Contract, ContractViolation

_BASE = [0.4, 0.3, 0.15, 0.1, 0.05]
_RNG = np.random.default_rng(31)
_ERRS = {
    "tier1": _RNG.normal(0, 1, 80).tolist(),
    "tier2": _RNG.normal(0, 3, 80).tolist(),
    "tier3": _RNG.normal(0, 0.5, 80).tolist(),
    "tier4": _RNG.normal(0, 2, 80).tolist(),
    "tier5": _RNG.normal(0, 0.2, 80).tolist(),
}
_PARTIAL = dict(_ERRS)
_PARTIAL["tier5"] = [1.0] * 3
_NEUTRAL = {f"tier{i}": [float(i)] * 5 for i in range(1, 6)}
_NONFIN = {"tier1": [float("nan")] * 20, "tier2": [float("inf")] * 20}


def _expected(base_weights, forward_pass_errors, alpha=0.7):
    if not forward_pass_errors:
        return base_weights
    n_tiers = len(base_weights)
    entropies = []
    for i in range(1, n_tiers + 1):
        errors = forward_pass_errors.get(f"tier{i}", [])
        if len(errors) < 10:
            entropies.append(1.0)
            continue
        arr = np.array(errors, dtype=float)
        arr = arr[np.isfinite(arr)]
        if len(arr) < 10:
            entropies.append(1.0)
            continue
        hist, _ = np.histogram(arr, bins=min(20, len(arr) // 3), density=True)
        hist = hist[hist > 0]
        if len(hist) < 2:
            entropies.append(1.0)
            continue
        hist = hist / hist.sum()
        entropies.append(float(-np.sum(hist * np.log2(hist + 1e-15))))
    total = sum(entropies)
    if total < 1e-10:
        return base_weights
    entropy_weights = [e / total for e in entropies]
    blended = []
    for bw, ew in zip(base_weights, entropy_weights, strict=False):
        shift = (1 - alpha) * (ew - bw)
        shift = max(-0.10, min(0.10, shift))
        blended.append(bw + shift)
    s = sum(blended)
    if s > 1e-10:
        blended = [w / s for w in blended]
    return blended


_CASES = (
    (_BASE, None),
    (_BASE, {}),
    (_BASE, _NEUTRAL),
    (_BASE, _NONFIN),
    (_BASE, _ERRS),
    (_BASE, _ERRS, 1.0),
    (_BASE, _ERRS, 0.0),
    (_BASE, _ERRS, 0.5),
    (_BASE, _PARTIAL),
)

ENTROPY_CONTRACT = Contract(
    name="_entropy_blend_weights",
    requires=None,
    ensures=lambda args, _kwargs, result: _close(result, _expected(*args)),
    cases=_CASES,
)


def _close(a, b) -> bool:
    """Compare at the 6-decimal precision the docstring pins."""
    return len(a) == len(b) and all(round(x, 6) == round(y, 6) for x, y in zip(a, b, strict=False))


def test_the_entropy_contract_holds():
    assert ENTROPY_CONTRACT.check(_entropy_blend_weights) == len(_CASES)


def test_the_passthrough_when_no_errors():
    assert _entropy_blend_weights(_BASE, None) == _BASE
    assert _entropy_blend_weights(_BASE, {}) == _BASE


def test_the_all_neutral_vector():
    got = _entropy_blend_weights(_BASE, _NEUTRAL)
    assert _close(got, [0.34, 0.27, 0.165, 0.13, 0.095])
    got2 = _entropy_blend_weights(_BASE, _NONFIN)
    assert _close(got2, [0.34, 0.27, 0.165, 0.13, 0.095])


def test_the_blended_vector_and_alpha():
    got = _entropy_blend_weights(_BASE, _ERRS)
    assert _close(got, [0.342264, 0.270911, 0.169112, 0.128989, 0.088724])
    assert abs(sum(got) - 1.0) < 1e-9
    # alpha=1.0 is the identity; alpha=0.0 is pure entropy.
    assert _close(_entropy_blend_weights(_BASE, _ERRS, 1.0), _BASE)
    assert _close(
        _entropy_blend_weights(_BASE, _ERRS, 0.0),
        [0.282122, 0.190935, 0.20097, 0.184913, 0.141061],
    )
    assert _close(
        _entropy_blend_weights(_BASE, _ERRS, 0.5),
        [0.303774, 0.251518, 0.181853, 0.148316, 0.11454],
    )


def test_the_partial_neutral_tier():
    assert _close(
        _entropy_blend_weights(_BASE, _PARTIAL),
        [0.351279, 0.279729, 0.178393, 0.13753, 0.05307],
    )


def test_the_contract_refuses_the_missing_renormalisation_mutation():
    def no_renorm(base_weights, forward_pass_errors, alpha=0.7):
        """Bad: skips the final renormalisation so the weights no longer sum to 1."""
        if not forward_pass_errors:
            return base_weights
        n_tiers = len(base_weights)
        entropies = []
        for i in range(1, n_tiers + 1):
            errors = forward_pass_errors.get(f"tier{i}", [])
            if len(errors) < 10:
                entropies.append(1.0)
                continue
            arr = np.array(errors, dtype=float)
            arr = arr[np.isfinite(arr)]
            if len(arr) < 10:
                entropies.append(1.0)
                continue
            hist, _ = np.histogram(arr, bins=min(20, len(arr) // 3), density=True)
            hist = hist[hist > 0]
            if len(hist) < 2:
                entropies.append(1.0)
                continue
            hist = hist / hist.sum()
            entropies.append(float(-np.sum(hist * np.log2(hist + 1e-15))))
        total = sum(entropies)
        if total < 1e-10:
            return base_weights
        entropy_weights = [e / total for e in entropies]
        return [
            bw + max(-0.10, min(0.10, (1 - alpha) * (ew - bw)))
            for bw, ew in zip(base_weights, entropy_weights, strict=False)
        ]

    # At alpha=0.7 the clamped shifts sum to zero, so renormalisation is a no-op
    # there; at alpha=0.0 the clamp binds and the sum leaves 1.0.
    assert not _close(no_renorm(_BASE, _ERRS, 0.0), _entropy_blend_weights(_BASE, _ERRS, 0.0))
    assert abs(sum(no_renorm(_BASE, _ERRS, 0.0)) - 1.0) > 1e-6
    try:
        ENTROPY_CONTRACT.check(no_renorm)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body that skips renormalisation.
        pass
    else:
        raise AssertionError("the clause accepted a body without renormalisation")


def test_the_contract_refuses_the_ignored_alpha_mutation():
    def ignore_alpha(base_weights, forward_pass_errors, alpha=0.7):
        """Bad: always uses the 0.7 blend factor, ignoring the alpha argument."""
        return _entropy_blend_weights(base_weights, forward_pass_errors, 0.7)

    try:
        ENTROPY_CONTRACT.check(ignore_alpha)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body that ignores the alpha argument.
        pass
    else:
        raise AssertionError("the clause accepted a body that ignores alpha")
