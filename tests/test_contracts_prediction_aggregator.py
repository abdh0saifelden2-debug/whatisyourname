"""R372: hundred-and-thirty-seventh contract -- `prediction_aggregator`'s inverse-RMSE
ensemble weights and the override-merge that keeps every model key.

The two docstrings state their rules:

    compute_ensemble_weights: "Compute inverse-RMSE ensemble weights from model metrics.
    ... Only entries with ``fitted=True`` and finite RMSE are used. ... Dict mapping
    ``model_name`` to normalised weight (sum = 1.0). Models with lower RMSE receive higher
    weight."

    _merge_weight_keys: "Merge override weights with base, keeping all model keys. Models
    present in override get their override weight. Models only in base keep a small
    residual weight."

Measured and pinned:

* **inverse-RMSE weighting**: RMSE 1.0 and 2.0 give **0.6667 / 0.3333**, summing to 1.0;
* **unfitted entries are skipped** (`fitted=False` -> the other model alone gets 1.0), a
  **NaN RMSE is skipped**, a **RMSE below `MIN_RMSE_FOR_WEIGHTING` (1e-10) is skipped**,
  and with no valid entry the result is **`{}`** (the caller handles it);
* **the best (lowest) RMSE per unique model NAME is kept** -- two `"a"` entries at 1.0 and
  0.5 plus `"b"` at 2.0 weight `a` at **0.8** and `b` at 0.2;
* `_merge_weight_keys` gives override keys their override weight and **base-only keys
  `base * 0.1`**, then normalises (`{a: 1.0, b: 1.0}` with override `{a: 2.0}` ->
  **a 0.952, b 0.048**), returns `{}` for two empty dicts and `{x: 1.0}` for an
  override-only merge.

**The discriminating case is the best-per-name rule.** A body that kept the LAST RMSE for
a duplicate name still returns normalised weights and would weight `"a"` from its worse
entry: with 1.0 then 0.5, keeping 1.0 gives `a` 0.6667 instead of **0.8**. The clause pins
the minimum.

NOT pinned here: `compute_bma_between_model_std` (which carries R-something's
"forecasts is no longer read" note), the stacking learner, `run_prediction_aggregation`
and the survival-aware weight variants.
"""

from __future__ import annotations

import math
import types

from operator1.contracts import Contract, ContractViolation
from operator1.models.prediction_aggregator import (
    MIN_RMSE_FOR_WEIGHTING,
    _merge_weight_keys,
    compute_ensemble_weights,
)


def _metric(name: str, rmse: float, fitted: bool = True) -> object:
    return types.SimpleNamespace(model_name=name, rmse=rmse, fitted=fitted)


def _ensures_ensemble(args, _kwargs, result) -> bool:
    metrics = args[0]
    if not isinstance(result, dict):
        return False
    model_rmse: dict[str, float] = {}
    for m in metrics:
        if not m.fitted:
            continue
        if math.isnan(m.rmse) or m.rmse < MIN_RMSE_FOR_WEIGHTING:
            continue
        # THE RULE: the BEST (lowest) RMSE per unique model name wins
        if m.model_name not in model_rmse or m.rmse < model_rmse[m.model_name]:
            model_rmse[m.model_name] = m.rmse
    if not model_rmse:
        return result == {}
    inv = {name: 1.0 / rmse for name, rmse in model_rmse.items()}
    total = sum(inv.values())
    if total <= 0:
        n = len(inv)
        return result == dict.fromkeys(inv, 1.0 / n)
    expected = {name: w / total for name, w in inv.items()}
    if set(result) != set(expected):
        return False
    return all(abs(result[k] - expected[k]) < 1e-12 for k in expected)


def _ensures_merge(args, _kwargs, result) -> bool:
    base, override = args[0], args[1]
    if not isinstance(result, dict):
        return False
    merged: dict[str, float] = {}
    for k in set(list(base.keys()) + list(override.keys())):
        # THE RULE: an override key keeps its weight; a base-only key keeps base * 0.1
        merged[k] = override[k] if k in override else base.get(k, 0.0) * 0.1
    total = sum(merged.values())
    if total > 0:
        merged = {k: v / total for k, v in merged.items()}
    if set(result) != set(merged):
        return False
    return all(abs(result[k] - merged[k]) < 1e-12 for k in merged)


_METRICS = (
    [_metric("a", 1.0), _metric("b", 2.0)],
    [_metric("a", 1.0), _metric("b", 2.0, fitted=False)],
    [_metric("a", float("nan")), _metric("b", 2.0)],
    [_metric("a", float("nan"))],
    [_metric("a", 1.0), _metric("a", 0.5), _metric("b", 2.0)],
    # the WORSE duplicate LAST: the only shape where min-per-name and last-wins differ
    [_metric("a", 0.5), _metric("a", 1.0), _metric("b", 2.0)],
    [_metric("a", 1e-12), _metric("b", 2.0)],
    [],
)
_MERGE_CASES = (
    ({"a": 1.0, "b": 1.0}, {"a": 2.0}),
    ({}, {}),
    ({}, {"x": 3.0}),
    ({"a": 1.0}, {"a": 1.0}),
    ({"a": 1.0}, {}),
)

ENSEMBLE_CONTRACT = Contract(
    name="compute_ensemble_weights", requires=None, ensures=_ensures_ensemble, cases=_METRICS
)
MERGE_CONTRACT = Contract(
    name="_merge_weight_keys", requires=None, ensures=_ensures_merge, cases=_MERGE_CASES
)


def test_the_two_contracts_hold():
    assert ENSEMBLE_CONTRACT.check(compute_ensemble_weights) == len(_METRICS)
    assert MERGE_CONTRACT.check(_merge_weight_keys) == len(_MERGE_CASES)


def test_the_inverse_rmse_weights_are_normalised():
    got = compute_ensemble_weights([_metric("a", 1.0), _metric("b", 2.0)])
    assert abs(got["a"] - 2.0 / 3.0) < 1e-12
    assert abs(got["b"] - 1.0 / 3.0) < 1e-12
    assert abs(sum(got.values()) - 1.0) < 1e-12


def test_unfitted_nan_and_below_floor_entries_are_skipped():
    assert compute_ensemble_weights([_metric("a", 1.0), _metric("b", 2.0, fitted=False)]) == {
        "a": 1.0
    }
    assert compute_ensemble_weights([_metric("a", float("nan")), _metric("b", 2.0)]) == {"b": 1.0}
    assert compute_ensemble_weights([_metric("a", 1e-12), _metric("b", 2.0)]) == {"b": 1.0}
    assert compute_ensemble_weights([_metric("a", float("nan"))]) == {}
    assert compute_ensemble_weights([]) == {}
    assert MIN_RMSE_FOR_WEIGHTING == 1e-10


def test_the_best_rmse_per_unique_model_name_wins():
    """The discriminating rule: the LOWEST rmse for a duplicate name is kept."""
    got = compute_ensemble_weights([_metric("a", 1.0), _metric("a", 0.5), _metric("b", 2.0)])
    assert abs(got["a"] - 0.8) < 1e-12, got["a"]
    assert abs(got["b"] - 0.2) < 1e-12
    # keeping the LATER (1.0) would give a 0.6667 instead
    assert abs(got["a"] - 2.0 / 3.0) > 0.1


def test_the_merge_keeps_base_only_keys_at_one_tenth_then_normalises():
    got = _merge_weight_keys({"a": 1.0, "b": 1.0}, {"a": 2.0})
    # a=2.0, b=0.1 -> 2.0/2.1 and 0.1/2.1
    assert abs(got["a"] - 2.0 / 2.1) < 1e-12, got
    assert abs(got["b"] - 0.1 / 2.1) < 1e-12
    assert _merge_weight_keys({}, {}) == {}
    assert _merge_weight_keys({}, {"x": 3.0}) == {"x": 1.0}
    assert _merge_weight_keys({"a": 1.0}, {}) == {"a": 1.0}


def test_the_contract_refuses_a_body_that_keeps_the_last_rmse_for_a_name():
    def keeps_last(metrics: list) -> dict[str, float]:
        """The pre-contract shortcut: a duplicate model name overwrites with its LAST rmse."""
        model_rmse: dict[str, float] = {}
        for m in metrics:
            if not m.fitted or math.isnan(m.rmse) or m.rmse < MIN_RMSE_FOR_WEIGHTING:
                continue
            model_rmse[m.model_name] = m.rmse
        if not model_rmse:
            return {}
        inv = {n: 1.0 / r for n, r in model_rmse.items()}
        total = sum(inv.values())
        return {n: w / total for n, w in inv.items()}

    # the WORSE rmse must come LAST for the two bodies to differ (my first fixture had
    # the better one last, so `min` and `last` agreed and the clause could not tell them
    # apart -- measured: both answered 0.8).
    metrics = [_metric("a", 0.5), _metric("a", 1.0), _metric("b", 2.0)]
    assert abs(keeps_last(metrics)["a"] - 2.0 / 3.0) < 1e-12
    try:
        ENSEMBLE_CONTRACT.check(keeps_last)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the last-wins body.
        pass
    else:
        raise AssertionError("the clause accepted the last-rmse-wins body")
    assert not _ensures_ensemble((metrics,), {}, keeps_last(metrics)), (
        "the clause accepted the worse rmse for a duplicated model name"
    )
