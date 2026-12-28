"""R476: two-hundred-and-sixty-eighth contract -- `operator1.features.
complexity_signals`: `_perm_entropy`, `_sample_entropy`, `_approx_entropy`,
`_lz_complexity`.

**DEFECT FOUND AND FIXED (R476):** `_perm_entropy` computed Shannon entropy as
`-sum(p * log2(p + 1e-15))`. For a single-pattern window (a constant series,
`p == 1`) that returns a **negative entropy** (`-6.196e-16`) because
`log2(1 + 1e-15) > 0`. The fix guards the log argument instead
(`np.maximum(probs, 1e-15)`) and clamps `h <= 0.0 -> 0.0`, which also clears the
`-0.0` the first fix left behind. Entropy is non-negative by definition.

The four helpers' contracts:

* `_perm_entropy(x, order=3, delay=1, normalize=True)`: fewer than 5 patterns ->
  NaN; ordinal-pattern frequencies, Shannon entropy in bits, divided by
  `log2(order!)` when normalized; **non-negative**.
* `_sample_entropy(x, order=2, r=None)`: NaN for a NaN input or `len < 10`;
  `r` defaults to `0.2 * std(x)`; `r < 1e-12` -> NaN; counts Chebyshev matches
  of length `m` and `m+1`, returns `-log(a/b)`; no `b` or no `a` matches -> NaN.
* `_approx_entropy(x, order=2, r=None)`: NaN for a NaN input or `len < 10`;
  returns `abs(phi(order) - phi(order+1))`.
* `_lz_complexity(s, normalize=True)`: `len < 2` -> NaN; distinct-substring
  count `c`; normalized `c / (n / log2(max(n, 2)))`.

Measured and pinned:

* `_perm_entropy` on a constant 20-array -> **0.0** (not `-6.2e-16`), sign bit
  clear; on a seeded 40-array -> **0.982092**; a two-pattern alternating series
  -> 0.386853; a 4-element array -> NaN;
* `_sample_entropy`: constant (r == 0) -> NaN; `len 5` -> NaN; a NaN input ->
  NaN; the seeded 40-array -> **1.673976**; `r=0.5` -> 1.05779;
* `_approx_entropy`: constant -> NaN; the seeded array -> **0.325342**;
* `_lz_complexity`: "10110010" -> **1.875** normalized, **5.0** unnormalized;
  "1" -> NaN; "00000000" -> 1.5.

**Discriminating cases:** the non-negative permutation entropy (a body without
the clamp returns a negative value), the `len < 10` NaN rule and the LZ
normalisation.

NOT pinned here: `compute_complexity_signals` (the rolling wrapper).
"""

from __future__ import annotations

import math

import numpy as np

from operator1.contracts import Contract, ContractViolation
from operator1.features.complexity_signals import (
    _approx_entropy,
    _lz_complexity,
    _perm_entropy,
    _sample_entropy,
)

_CONST20 = np.ones(20)
_RNG = np.random.default_rng(11)
_X40 = _RNG.normal(0, 1, 40)
_SHORT5 = np.arange(5)
# 6 elements with repeated patterns: matches exist, so only the len<10 guard
# returns NaN (a guard-less body returns -log(a/b) = 1.0986...).
_SHORT6 = np.array([1.0, 1.0, 1.0, 1.0, 2.0, 1.0])
_WITH_NAN = np.array([1.0, np.nan, 3.0] * 5)
_ALT = np.array([1.0, 2.0, 1.0, 2.0, 1.0, 2.0, 1.0, 2.0])
_SHORT4 = np.arange(4)


def _close(a: float, b: float) -> bool:
    if np.isnan(a) and np.isnan(b):
        return True
    if np.isnan(a) or np.isnan(b):
        return False
    return abs(float(a) - float(b)) < 1e-5


_PERM_EXPECTED = {
    id(_CONST20): 0.0,
    id(_X40): 0.982092,
    id(_ALT): 0.386853,
    id(_SHORT4): float("nan"),
}


def _perm_ok(result, arr) -> bool:
    if arr is _CONST20:
        # entropy is non-negative by definition: require exactly 0.0, no sign bit
        return result == 0.0 and not np.signbit(result)
    return _close(result, _PERM_EXPECTED[id(arr)])


_PERM_CONTRACT = Contract(
    name="_perm_entropy",
    requires=None,
    ensures=lambda args, _kwargs, result: _perm_ok(result, args[0]),
    cases=tuple((a,) for a in (_CONST20, _X40, _ALT, _SHORT4)),
)

_SAMPLE_EXPECTED = {
    id(_CONST20): float("nan"),
    id(_SHORT5): float("nan"),
    id(_SHORT6): float("nan"),
    id(_WITH_NAN): float("nan"),
    id(_X40): 1.673976,
}
_SAMPLE_CONTRACT = Contract(
    name="_sample_entropy",
    requires=None,
    ensures=lambda args, _kwargs, result: _close(result, _SAMPLE_EXPECTED[id(args[0])]),
    cases=tuple((a,) for a in (_CONST20, _SHORT5, _SHORT6, _WITH_NAN, _X40)),
)

_APPROX_EXPECTED = {id(_CONST20): float("nan"), id(_X40): 0.325342}
_APPROX_CONTRACT = Contract(
    name="_approx_entropy",
    requires=None,
    ensures=lambda args, _kwargs, result: _close(result, _APPROX_EXPECTED[id(args[0])]),
    cases=tuple((a,) for a in (_CONST20, _X40)),
)

_LZ_EXPECTED = {"10110010": 1.875, "1": float("nan"), "00000000": 1.5}
_LZ_CONTRACT = Contract(
    name="_lz_complexity",
    requires=None,
    ensures=lambda args, _kwargs, result: _close(result, _LZ_EXPECTED[args[0]]),
    cases=tuple((s,) for s in _LZ_EXPECTED),
)


def test_the_perm_entropy_contract_holds():
    assert _PERM_CONTRACT.check(_perm_entropy) == 4


def test_the_perm_entropy_is_non_negative():
    v = _perm_entropy(_CONST20)
    assert v == 0.0
    assert not np.signbit(v), "the entropy is a signed -0.0"
    assert _perm_entropy(_CONST20, normalize=False) == 0.0


def test_the_perm_entropy_values():
    assert _close(_perm_entropy(_X40), 0.982092)
    assert _close(_perm_entropy(_ALT), 0.386853)
    assert np.isnan(_perm_entropy(_SHORT4))


def test_the_sample_entropy_contract_holds():
    assert _SAMPLE_CONTRACT.check(_sample_entropy) == 5


def test_the_sample_entropy_values():
    assert np.isnan(_sample_entropy(_CONST20))
    assert np.isnan(_sample_entropy(_SHORT5))
    assert np.isnan(_sample_entropy(_WITH_NAN))
    assert _close(_sample_entropy(_X40), 1.673976)
    assert _close(_sample_entropy(_X40, r=0.5), 1.05779)


def test_the_approx_entropy_contract_holds():
    assert _APPROX_CONTRACT.check(_approx_entropy) == 2


def test_the_approx_entropy_values():
    assert np.isnan(_approx_entropy(_CONST20))
    assert _close(_approx_entropy(_X40), 0.325342)


def test_the_lz_contract_holds():
    assert _LZ_CONTRACT.check(_lz_complexity) == 3


def test_the_lz_values():
    assert _close(_lz_complexity("10110010"), 1.875)
    assert _close(_lz_complexity("10110010", normalize=False), 5.0)
    assert np.isnan(_lz_complexity("1"))
    assert _close(_lz_complexity("00000000"), 1.5)


def test_the_contract_refuses_the_epsilon_in_log_mutation():
    def epsilon_in_log(x: np.ndarray, order: int = 3, delay: int = 1, normalize: bool = True):
        """Bad: the pre-fix form -- log2(p + 1e-15) makes a constant series negative."""
        x = np.asarray(x, dtype=float)
        n = len(x)
        n_patterns = n - (order - 1) * delay
        if n_patterns < 5:
            return float("nan")
        counts: dict[tuple, int] = {}
        for i in range(n_patterns):
            pat = tuple(np.argsort(x[i : i + order * delay : delay]))
            counts[pat] = counts.get(pat, 0) + 1
        total = sum(counts.values())
        probs = np.array([c / total for c in counts.values()])
        h = -np.sum(probs * np.log2(probs + 1e-15))  # MUTATION: the old epsilon
        if normalize:
            h_max = np.log2(math.factorial(order))
            if h_max > 0:
                h /= h_max
        return float(h)

    got = epsilon_in_log(_CONST20)
    assert got < 0.0
    try:
        _PERM_CONTRACT.check(epsilon_in_log)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the negative entropy.
        pass
    else:
        raise AssertionError("the clause accepted the negative entropy")


def test_the_contract_refuses_the_no_length_guard_mutation():
    def no_length_guard(x: np.ndarray, order: int = 2, r: float | None = None) -> float:
        """Bad: drops the len < 10 guard, so a 5-element array yields a number."""
        x = np.asarray(x, dtype=float)
        if np.isnan(x).any():
            return float("nan")
        if r is None:
            r = 0.2 * np.std(x)
        if r < 1e-12:
            return float("nan")
        n = len(x)

        def _count(tl: int) -> int:
            count = 0
            templates = np.array([x[i : i + tl] for i in range(n - tl + 1)])
            for i in range(len(templates)):
                for j in range(i + 1, len(templates)):
                    if np.max(np.abs(templates[i] - templates[j])) < r:
                        count += 1
            return count

        a = _count(order + 1)
        b = _count(order)
        if b == 0 or a == 0:
            return float("nan")
        return -np.log(a / b)

    # the guard is what makes this NaN; without it the value is a number.
    # [1,1,1,1,2,1] has template matches, so only the len<10 guard yields NaN.
    assert np.isnan(_sample_entropy(_SHORT6))
    assert not np.isnan(no_length_guard(_SHORT6))
    assert abs(no_length_guard(_SHORT6) - 1.0986122886681098) < 1e-9
    try:
        _SAMPLE_CONTRACT.check(no_length_guard)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the dropped length guard.
        pass
    else:
        raise AssertionError("the clause accepted the dropped length guard")
