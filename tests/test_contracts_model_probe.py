"""R345: hundred-and-tenth contract -- `model_probe`: the deterministic-seed block, the
seed-sensitivity table, the result fingerprint and the fallback detector.

The module docstring states the problem it solves and the two helpers' rules:

    "a model that is stochastic by construction (the particle filter draws noise)
    returns slightly different values on every call, so a test cannot tell 'the model
    changed' from 'the dice changed'. ``probe()`` fixes that by seeding deterministically,
    and ``is_seed_sensitive()`` tells you which models need that treatment."

`seeded` states its own rule: "Restores the previous global RNG state on exit, so a test
that seeds does not change what any later test sees." `oracle` states its purpose: "A
stable, comparable fingerprint of any model result ... reduces any of them to a string
that two equivalent results share and any numeric change breaks". `used_fallback` states
its rule: "Both torch models silently degrade to a tree/linear estimator when torch is
missing ... This inspects the result's metrics for the fallback marker and returns a
short reason, or an empty string when the real model ran."

Measured and pinned:

* `seeded` **restores the NumPy global RNG state** on exit, is **deterministic** for the
  same seed (same draws twice) and **differs for a different seed**;
* `is_seed_sensitive` is **`True` only for the three recorded names**
  (`fit_transformer`, `fit_particle_filter`, `fit_lstm`), and **False for an unknown
  name** ("treat as deterministic");
* `oracle` is a **16-character hex string**, identical for equal inputs, **different for a
  1e-7 numeric change**, **order-sensitive for a list** (`[1,2]` != `[2,1]`), and handles
  a DataFrame;
* `used_fallback` returns **`""` for a result with no metrics**, **`""` for the correct
  model**, **the model name for a name containing "fallback"**, the **error text when it
  names a missing dependency** (`"requires torch"`), and the **`expected model_name ...`
  message** when `expected_name` maps to a different name (`fit_lstm` -> `"lstm"` vs
  `"gradient_boosting"`), including when the metrics arrive inside a **tuple**.

**The discriminating case is `seeded`'s restore.** A body that seeded and did NOT restore
still produces the deterministic draws, so every determinism test passes -- and it
**leaks the seed into every later test** ("a test that seeds does not change what any
later test sees"). The clause pins the restore.

NOT pinned here: `probe()`'s adapter registry and `_run_registry_cli` (the CLI's verdict
format), and the `SEED_SENSITIVE` measurement itself (its membership is pinned, not
re-measured here).
"""

from __future__ import annotations

import random
import types
from contextlib import contextmanager

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.model_probe import (
    EXPECTED_MODEL_NAME,
    SEED_SENSITIVE,
    is_seed_sensitive,
    oracle,
    seeded,
    used_fallback,
)


def _ensures_seeded(args, _kwargs, result) -> bool:
    # `seeded` is a CONTEXT MANAGER: the contract hands us the object it returned, so the
    # clause must ENTER THAT OBJECT -- re-calling the module's `seeded` would test the
    # real one every time and accept a leaky body (a measured slip of mine).
    if not hasattr(result, "__enter__"):
        return False
    np_state_before = np.random.get_state()
    py_state_before = random.getstate()
    with result:
        float(np.random.rand())
    np_state_after = np.random.get_state()
    py_state_after = random.getstate()
    # THE RULE: the previous global RNG state is restored on exit
    if not np.array_equal(np_state_before[1], np_state_after[1]):
        return False
    return py_state_before == py_state_after


def _ensures_seed_sensitive(args, _kwargs, result) -> bool:
    name = args[0]
    if not isinstance(result, bool):
        return False
    # THE RULE: only the recorded names, and unknown is False
    return result == (name in SEED_SENSITIVE)


def _ensures_oracle(args, _kwargs, result) -> bool:
    if not isinstance(result, str):
        return False
    if len(result) != 16:
        return False
    return all(c in "0123456789abcdef" for c in result)


def _ensures_fallback(args, _kwargs, result) -> bool:
    result_obj = args[0]
    expected_name = args[1] if len(args) > 1 else None
    if not isinstance(result, str):
        return False
    metrics = getattr(result_obj, "metrics", None)
    if metrics is None and isinstance(result_obj, tuple):
        metrics = next(
            (x for x in result_obj if hasattr(x, "model_name") or hasattr(x, "error")), None
        )
    if metrics is None and (hasattr(result_obj, "model_name") or hasattr(result_obj, "error")):
        metrics = result_obj
    if metrics is None:
        # no metrics at all: the documented "empty string when the real model ran"
        return result == ""
    items = metrics if isinstance(metrics, (list, tuple)) else [metrics]
    expected = EXPECTED_MODEL_NAME.get(expected_name or "")
    for m in items:
        name = str(getattr(m, "model_name", "") or "")
        if expected and name and name != expected and "fallback" not in name.lower():
            return result.startswith("expected model_name")
        err = str(getattr(m, "error", "") or "")
        if "fallback" in name.lower():
            return result == name[:120]
        if "requires torch" in err.lower() or "not installed" in err.lower():
            return result == err[:120]
    return result == ""


_SEEDED_CASES = ((42,), (7,), (0,))
_SENSITIVE_CASES = (
    ("fit_transformer",),
    ("fit_particle_filter",),
    ("fit_lstm",),
    ("fit_ets",),
    ("not_a_model",),
)
_ORACLE_CASES = (
    (1.0,),
    ({"a": 1.0},),
    ([1, 2],),
    (pd.DataFrame({"x": [1.0, 2.0]}),),
    (np.array([1.0, 2.0]),),
)
_FALLBACK_CASES = (
    (1.0,),
    (types.SimpleNamespace(model_name="ets", error=""),),
    (types.SimpleNamespace(model_name="transformer_fallback", error=""),),
    (types.SimpleNamespace(model_name="x", error="requires torch"),),
    (types.SimpleNamespace(model_name="gradient_boosting", error=""), "fit_lstm"),
    (([1.0], types.SimpleNamespace(model_name="gradient_boosting", error="")), "fit_lstm"),
)

SEEDED_CONTRACT = Contract(
    name="seeded", requires=None, ensures=_ensures_seeded, cases=_SEEDED_CASES
)
SENSITIVE_CONTRACT = Contract(
    name="is_seed_sensitive", requires=None, ensures=_ensures_seed_sensitive, cases=_SENSITIVE_CASES
)
ORACLE_CONTRACT = Contract(
    name="oracle", requires=None, ensures=_ensures_oracle, cases=_ORACLE_CASES
)
FALLBACK_CONTRACT = Contract(
    name="used_fallback", requires=None, ensures=_ensures_fallback, cases=_FALLBACK_CASES
)


def test_the_four_contracts_hold():
    assert SEEDED_CONTRACT.check(seeded) == len(_SEEDED_CASES)
    assert SENSITIVE_CONTRACT.check(is_seed_sensitive) == len(_SENSITIVE_CASES)
    assert ORACLE_CONTRACT.check(oracle) == len(_ORACLE_CASES)
    assert FALLBACK_CONTRACT.check(used_fallback) == len(_FALLBACK_CASES)


def test_seeded_is_deterministic_and_restores_the_global_state():
    with seeded(7):
        a = np.random.rand()
        b = random.random()
    with seeded(7):
        a2 = np.random.rand()
        b2 = random.random()
    assert a == a2 and b == b2
    with seeded(99):
        a3 = np.random.rand()
    assert a3 != a
    # state restored: the next draw is what it would have been
    before = np.random.get_state()[1][:5].tolist()
    with seeded(1234):
        np.random.rand()
    after = np.random.get_state()[1][:5].tolist()
    assert before == after


def test_only_the_three_recorded_models_are_seed_sensitive():
    assert set(SEED_SENSITIVE) == {"fit_transformer", "fit_particle_filter", "fit_lstm"}
    assert is_seed_sensitive("fit_particle_filter") is True
    assert is_seed_sensitive("fit_ets") is False
    assert is_seed_sensitive("not_a_model") is False, (
        "an unknown name must be treated as deterministic"
    )


def test_the_oracle_is_a_stable_hex_fingerprint_that_breaks_on_a_numeric_change():
    assert oracle({"a": 1.0}) == oracle({"a": 1.0})
    assert oracle({"a": 1.0}) != oracle({"a": 1.0000001})
    assert len(oracle(1.0)) == 16
    assert oracle([1, 2]) != oracle([2, 1]), "the fingerprint is not order-sensitive"
    assert isinstance(oracle(pd.DataFrame({"x": [1.0, 2.0]})), str)


def test_used_fallback_reports_each_documented_marker():
    assert used_fallback(1.0) == ""
    assert used_fallback(types.SimpleNamespace(model_name="ets", error="")) == ""
    assert used_fallback(types.SimpleNamespace(model_name="transformer_fallback", error="")) == (
        "transformer_fallback"
    )
    assert used_fallback(types.SimpleNamespace(model_name="x", error="requires torch")) == (
        "requires torch"
    )
    wrong = used_fallback(
        types.SimpleNamespace(model_name="gradient_boosting", error=""), "fit_lstm"
    )
    assert wrong.startswith("expected model_name"), wrong
    # the metrics can arrive inside a tuple (fit_lstm's shape)
    in_tuple = used_fallback(
        ([1.0], types.SimpleNamespace(model_name="gradient_boosting", error="")), "fit_lstm"
    )
    assert in_tuple.startswith("expected model_name"), in_tuple


def test_the_contract_refuses_a_body_that_does_not_restore_the_rng_state():
    @contextmanager
    def _leaky_seed(seed: int = 42):
        """The pre-contract shortcut: seed and never restore."""
        np.random.seed(seed)
        random.seed(seed)
        yield

    try:
        SEEDED_CONTRACT.check(_leaky_seed)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the non-restoring body.
        pass
    else:
        raise AssertionError("the clause accepted a body that leaks its seed")
