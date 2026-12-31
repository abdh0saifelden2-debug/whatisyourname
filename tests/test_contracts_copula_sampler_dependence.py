"""R524: three-hundred-and-seventeenth contract -- the copula sampler must produce
samples whose correlation tracks the copula it was given, not independent noise.

**DEFECT FOUND AND FIXED (R524): `generate_copula_correlated_samples` read a field that
does not exist, so it always returned INDEPENDENT samples while its docstring promised
correlated ones -- and the ledger had already classified it as "superseded-by-design,
returns real values".**

`generate_copula_correlated_samples` documents itself as: "Instead of independent
sampling (which underestimates joint tail risk), this uses the copula's dependence
structure to produce realistic correlated scenarios." It then does:

    corr_matrix = getattr(copula_result, "correlation_matrix", None)   # ALWAYS None
    if corr_matrix is None:
        tail_dep = getattr(copula_result, "tail_dependence", 0.0)     # a dict, not a float
        if isinstance(tail_dep, (int, float)) and tail_dep > 0:       # ALWAYS False
            ...
        else:
            return rng.random((n_samples, n_variables))               # independent

`CopulaResult` (`models/copula.py:26-51`) has **`copula_correlation`** (a
`{var: {var: float}}` dict, populated at `:393` and `:533`) and **`tail_dependence`**
as a `dict` of pair -> float -- there is no `correlation_matrix` and no scalar
tail dependence. Measured on a real `CopulaResult` carrying a **0.9** correlation:
the function returned samples whose correlation was **0.0186** (i.e. independent),
and the second fallback was dead for the same reason.

The live path already reads the same object correctly at
`stages/stage6_ensemble.py:489`, which is what settles the field name.

Fixed: read `copula_correlation` and build the matrix the way the live path does
(truncate/pad to `n_variables`, unit diagonal), and repair the `tail_dependence`
fallback to average the dict's positive coefficients. Measured after the fix:
**0.887** for a 0.9 matrix, **0.2022** for a 0.2 matrix, **0.5816** for
tail-dependence-only, and **0.004** when the object genuinely carries no dependence
information (the legitimate independent fallback is preserved).

Pinned (clause 24 / Rattle): `requires` states the input shape; `ensures` states the
RULE -- a copula with a strong correlation must yield samples whose empirical
correlation is in the same direction and of comparable size, and a copula with none
must stay independent; the cases cover both a strong matrix and the empty object; the
last test substitutes the pre-fix body (which returns `rng.random`) and REQUIRES THE
CLAUSE to refuse it.
"""

from __future__ import annotations

import numpy as np

from operator1.contracts import Contract, ContractViolation
from operator1.models.copula import CopulaResult
from operator1.models.model_synergies import generate_copula_correlated_samples

_N = 4000


def _strong_copula() -> CopulaResult:
    c = CopulaResult(available=True)
    c.copula_correlation = {"a": {"a": 1.0, "b": 0.9}, "b": {"a": 0.9, "b": 1.0}}
    return c


def _empty_copula() -> CopulaResult:
    return CopulaResult(available=True)


def _sample_corr(copula: CopulaResult, n_variables: int = 2) -> float:
    s = generate_copula_correlated_samples(_N, n_variables, copula)
    return float(np.corrcoef(s[:, 0], s[:, 1])[0, 1])


def _requires(n_samples, n_variables, copula) -> bool:
    return (
        n_samples > 0
        and n_variables >= 2
        and copula is not None
        and bool(getattr(copula, "available", False))
    )


def _expected_rho(copula) -> float | None:
    """The correlation the copula itself claims, or None when it claims none."""
    matrix = getattr(copula, "copula_correlation", None) or {}
    keys = list(matrix)
    if keys:
        return float(matrix[keys[0]].get(keys[1], 0.0))
    td = getattr(copula, "tail_dependence", None) or {}
    if isinstance(td, dict) and td:
        return min(0.95, (sum(float(v) for v in td.values()) / len(td)) * 1.5)
    return None


def _ensures(args, _kwargs, result) -> bool:
    """The RULE: the sample correlation must track the copula's own dependence.

    * a copula that claims a strong correlation must yield samples with one of
      comparable magnitude and the same sign (pre-fix this was ~0.02);
    * a copula that claims none must stay independent.
    """
    _n, _nv, copula = args
    corr = float(np.corrcoef(result[:, 0], result[:, 1])[0, 1])
    if not (-1.0 <= corr <= 1.0):
        return False
    expected = _expected_rho(copula)
    if expected is None:
        return abs(corr) < 0.15
    if abs(expected) >= 0.5:
        return abs(corr) >= 0.5 and (corr > 0) == (expected > 0)
    return abs(corr) < 0.5


def _cases():
    """The real argument tuples of the sampler -- the Contract unpacks a case as args."""
    return ((_N, 2, _strong_copula()), (_N, 2, _empty_copula()))


def _contract() -> Contract:
    """A factory: the case objects are fresh per check (the R390 shape)."""
    return Contract(
        name="generate_copula_correlated_samples",
        requires=_requires,
        ensures=_ensures,
        cases=_cases(),
    )


def _measure(*args):
    return args


def test_the_contract_holds():
    assert _contract().check(generate_copula_correlated_samples) == 2


def test_a_strong_copula_produces_correlated_samples():
    """The discriminator: pre-fix this was ~0.02 (independent)."""
    assert _sample_corr(_strong_copula()) > 0.5


def test_a_weaker_matrix_produces_weaker_correlation():
    """The output must TRACK the input, not just be non-zero."""
    weak = CopulaResult(available=True)
    weak.copula_correlation = {"a": {"a": 1.0, "b": 0.2}, "b": {"a": 0.2, "b": 1.0}}
    strong = _sample_corr(_strong_copula())
    light = _sample_corr(weak)
    assert strong > light, "the sample correlation does not follow the copula's own"


def test_no_dependence_information_stays_independent():
    """The legitimate fallback must survive the fix."""
    assert abs(_sample_corr(_empty_copula())) < 0.15


def test_tail_dependence_dict_alone_is_used():
    """The second dead path: `tail_dependence` is a dict, not a scalar."""
    c = CopulaResult(available=True)
    c.tail_dependence = {"a_b": 0.4}
    assert _sample_corr(c) > 0.2, "the tail-dependence fallback is still dead"


def test_the_contract_refuses_the_pre_fix_body():
    """Clause 24 / Rattle: the pre-fix body returns independent samples."""

    def broken_body(n_samples, n_variables, copula):
        rng = np.random.default_rng(42)
        return rng.random((200, n_variables))

    try:
        _contract().check(broken_body)
    except ContractViolation as exc:
        assert "ensures violated" in str(exc)
    else:
        raise AssertionError("the clause accepted independent samples for a 0.9 copula")
