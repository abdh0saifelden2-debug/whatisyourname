"""R430: two-hundred-and-twenty-second contract -- `analysis.adaptive_model_params.
compute_adaptive_contagion_prob`, the copula-tail-dependence to per-entity
contagion-probability mapping.

The docstring states the contract:

    Dict mapping variable pairs to contagion probabilities.
    If copula unavailable, returns empty dict (caller uses default).

The body: copula_result None or missing/non-dict `tail_dependence` ->
**empty dict** (NOT the `default=0.3` parameter, which is accepted for signature
compatibility and NEVER READ -- R148); each `(pair_key, lambda_val)` item with a
finite numeric value is clamped to **[0.05, 0.95]** ("never zero, never certain")
and stored under `str(pair_key)`; non-numeric values (strings) and NaN are
skipped; the keys are stringified, so int/float keys become `"0"`, `"1.5"`.
Logs a summary when probs is non-empty.

Measured and pinned:

* `None` -> `{}`; missing `tail_dependence` attr -> `{}`; empty dict -> `{}`;
  non-dict (a list of tuples) -> `{}`;
* plain tail_dependence `{"AAPL_MSFT": 0.85, "MSFT_GOOG": 0.6}` ->
  `{"AAPL_MSFT": 0.85, "MSFT_GOOG": 0.6}`;
* numpy float64 values are accepted (they subclass float) -> same dict;
  numpy int64 values are NOT (`isinstance(np.int64, float)` is False) -> `{}`;
* **the clamp**: `{1.5, 1.0, 0.99}` all -> **0.95**; `{-1.0, 0.0, 0.04}` all ->
  **0.05**;
* NaN values are dropped; non-numeric strings are dropped; a dict whose only
  values are NaN/strings -> `{}`;
* mixed keys `{0: 0.7, "k2": 0.3, 1.5: 0.2}` -> `{"0": 0.7, "k2": 0.3, "1.5": 0.2}`
  (keys stringified);
* a bool value `True`/`False` is numeric (bool subclasses int) and clamps to
  **0.95** / **0.05**.

**RECORDED, not a defect:** the `isinstance(lambda_val, (int, float))` guard
rejects `np.float32`/`np.int64` values, which would silently return `{}`. The
real producer (`copula._estimate_tail_dependence` and `_fit_empirical_copula`)
always emits Python floats (`round(float(dep), 4)`), so no reachable call site
hits the gap; fixed here only as a discriminating case, not a production change.

**Discriminating cases:** the None/missing/producer-shape returns (`{}` vs the
`default=0.3` argument), the clamp bounds, NaN dropping, and key stringification.

NOT pinned here: `compute_adaptive_participation_rate`, `compute_regime_risk_
multiplier` and the rest of the module.
"""

from __future__ import annotations

import types

import numpy as np

from operator1.analysis.adaptive_model_params import compute_adaptive_contagion_prob
from operator1.contracts import Contract, ContractViolation


def _ns(d):
    return types.SimpleNamespace(tail_dependence=d)


def _expected(copula_result, default: float = 0.3) -> dict[str, float]:
    if copula_result is None:
        return {}
    tail_dep = getattr(copula_result, "tail_dependence", None)
    if not tail_dep or not isinstance(tail_dep, dict):
        return {}
    out: dict[str, float] = {}
    for pair_key, lambda_val in tail_dep.items():
        if isinstance(lambda_val, (int, float)) and not np.isnan(lambda_val):
            out[str(pair_key)] = round(max(0.05, min(0.95, float(lambda_val))), 6)
    return out


_CASES = (
    (None,),
    (types.SimpleNamespace(other=1),),
    (_ns({}),),
    (_ns([("a", 0.5)]),),
    (_ns({"AAPL_MSFT": 0.85, "MSFT_GOOG": 0.6}),),
    (_ns({"AAPL_MSFT": np.float64(0.85), "MSFT_GOOG": np.float64(0.6)}),),
    (_ns({"A": np.int64(1), "B": np.int64(0)}),),
    (_ns({"A": True, "B": False, "C": 0.4}),),
    (_ns({"A": float("nan"), "B": 0.4}),),
    (_ns({"A": 1.5, "B": 1.0, "C": 0.99}),),
    (_ns({"A": -1.0, "B": 0.0, "C": 0.04}),),
    (_ns({"A": "0.5", "B": 0.4}),),
    (_ns({0: 0.7, "k2": 0.3, 1.5: 0.2}),),
    (_ns({"A": float("nan"), "B": "x"}),),
)

CONTAGION_CONTRACT = Contract(
    name="compute_adaptive_contagion_prob",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected(*args),
    cases=_CASES,
)


def test_the_contagion_probability_contract_holds():
    assert CONTAGION_CONTRACT.check(compute_adaptive_contagion_prob) == len(_CASES)


def test_the_unavailable_copula_is_an_empty_dict_not_the_default():
    assert compute_adaptive_contagion_prob(None) == {}
    assert compute_adaptive_contagion_prob(types.SimpleNamespace(other=1)) == {}
    assert compute_adaptive_contagion_prob(_ns({})) == {}
    assert compute_adaptive_contagion_prob(_ns([("a", 0.5)])) == {}


def test_the_plain_tail_dependence_is_mapped_and_clamped():
    got = compute_adaptive_contagion_prob(_ns({"AAPL_MSFT": 0.85, "MSFT_GOOG": 0.6}))
    assert got == {"AAPL_MSFT": 0.85, "MSFT_GOOG": 0.6}
    high = compute_adaptive_contagion_prob(_ns({"A": 1.5, "B": 1.0, "C": 0.99}))
    assert high == {"A": 0.95, "B": 0.95, "C": 0.95}
    low = compute_adaptive_contagion_prob(_ns({"A": -1.0, "B": 0.0, "C": 0.04}))
    assert low == {"A": 0.05, "B": 0.05, "C": 0.05}


def test_nan_and_non_numeric_values_are_dropped():
    got = compute_adaptive_contagion_prob(_ns({"A": float("nan"), "B": 0.4}))
    assert got == {"B": 0.4}
    assert compute_adaptive_contagion_prob(_ns({"A": "0.5", "B": 0.4})) == {"B": 0.4}
    assert compute_adaptive_contagion_prob(_ns({"A": float("nan"), "B": "x"})) == {}


def test_keys_are_stringified():
    got = compute_adaptive_contagion_prob(_ns({0: 0.7, "k2": 0.3, 1.5: 0.2}))
    assert got == {"0": 0.7, "k2": 0.3, "1.5": 0.2}


def test_numpy_float64_is_accepted_but_int64_and_float32_are_not():
    got = compute_adaptive_contagion_prob(
        _ns({"AAPL_MSFT": np.float64(0.85), "MSFT_GOOG": np.float64(0.6)})
    )
    assert got == {"AAPL_MSFT": 0.85, "MSFT_GOOG": 0.6}
    # np.int64 does not subclass Python int/float -> silently dropped, {}.
    assert compute_adaptive_contagion_prob(_ns({"A": np.int64(1), "B": np.int64(0)})) == {}
    assert compute_adaptive_contagion_prob(_ns({"A": np.float32(0.5)})) == {}


def test_bool_values_are_numeric_and_clamp_to_the_bounds():
    got = compute_adaptive_contagion_prob(_ns({"A": True, "B": False, "C": 0.4}))
    assert got == {"A": 0.95, "B": 0.05, "C": 0.4}


def test_the_contract_refuses_the_default_applied_mutation():
    def default_applied(copula_result, default: float = 0.3):
        """Bad: returns a dict with the default when the copula is unavailable."""
        if copula_result is None:
            return {"fallback": default}
        tail_dep = getattr(copula_result, "tail_dependence", None)
        if not tail_dep or not isinstance(tail_dep, dict):
            return {"fallback": default}
        return {str(k): float(v) for k, v in tail_dep.items()}

    assert default_applied(None) != compute_adaptive_contagion_prob(None)
    try:
        CONTAGION_CONTRACT.check(default_applied)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body that substitutes the default.
        pass
    else:
        raise AssertionError("the clause accepted a body that applies the never-read default")


def test_the_contract_refuses_the_unclamped_mutation():
    def unclamped(copula_result, default: float = 0.3):
        """Bad: no [0.05, 0.95] clamp -- out-of-range values pass through."""
        if copula_result is None:
            return {}
        tail_dep = getattr(copula_result, "tail_dependence", None)
        if not tail_dep or not isinstance(tail_dep, dict):
            return {}
        return {
            str(k): float(v)
            for k, v in tail_dep.items()
            if isinstance(v, (int, float)) and not np.isnan(v)
        }

    assert unclamped(_ns({"A": 1.5, "B": 0.0})) != compute_adaptive_contagion_prob(
        _ns({"A": 1.5, "B": 0.0})
    )
    try:
        CONTAGION_CONTRACT.check(unclamped)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body without the clamp.
        pass
    else:
        raise AssertionError("the clause accepted an unclamped body")
