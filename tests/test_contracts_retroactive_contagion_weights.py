"""R461: two-hundred-and-fifty-third contract -- `analysis.
retroactive_calibration.calibrate_group_contagion_weights`, the per-group
contagion weights calibrated from lower-tail correlation.

The body:

* **defaults** (`_DEFAULT_WEIGHTS`): parent_companies 2.8, subsidiaries 2.3,
  competitors 1.0, suppliers 1.2, customers 1.1, financial_institutions 1.3,
  logistics 0.8, regulators 0.5 -- returned unchanged when `linked_caches` or
  `entity_groups` is falsy, when `return_1d` is absent from the target, or when
  the target has **fewer than 30** non-NaN returns;
* otherwise, per group: for each entity id present in `linked_caches` with a
  `return_1d` column, align target/peer on the index (dropna); skip pairs with
  **fewer than 20** aligned rows; `q10 = target.quantile(0.10)`,
  `tail_mask = target <= q10`; when **at least 5** tail rows, append
  `abs(tail_corr)` unless NaN; with any correlations,
  `weight = round(0.5 + 2.5 * mean(correlations), 2)`; groups with no usable
  correlation keep their default.

Measured and pinned (n=200 seeded, peer1 = target + small noise, peer2
uncorrelated):

* no caches / no groups / no `return_1d` / a 10-row target -> the **exact
  default dict**;
* the calibration frame: **competitors 2.8** (the strong tail correlation caps
  the weight), **suppliers 0.91**, **customers 1.1** (the group's only entity is
  missing from `linked_caches`, so it keeps the default), and the untouched
  parent_companies 2.8 / subsidiaries 2.3; the result is stable across calls.

**Discriminating cases:** the four default-ladder exits, the 2.8/0.91 calibrated
pair, the default-kept missing group, and the weight formula's round-2.

NOT pinned here: `calibrate_regime_affinities`, `calibrate_tier_model_priors`,
`run_retroactive_calibration` and the rest of the module.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.retroactive_calibration import calibrate_group_contagion_weights
from operator1.contracts import Contract, ContractViolation

_DEFAULTS = {
    "parent_companies": 2.8,
    "subsidiaries": 2.3,
    "competitors": 1.0,
    "suppliers": 1.2,
    "customers": 1.1,
    "financial_institutions": 1.3,
    "logistics": 0.8,
    "regulators": 0.5,
}
_RNG = np.random.default_rng(7)
_N = 200
_T = _RNG.normal(0, 0.01, _N)
_PEER1 = _T + _RNG.normal(0, 0.002, _N)
_PEER2 = _RNG.normal(0, 0.01, _N)
_IDX = pd.RangeIndex(_N)
_TARGET = pd.DataFrame({"return_1d": _T}, index=_IDX)
_LINKED = {
    "e1": pd.DataFrame({"return_1d": _PEER1}, index=_IDX),
    "e2": pd.DataFrame({"return_1d": _PEER2}, index=_IDX),
}
_GROUPS = {
    "competitors": ["e1"],
    "suppliers": ["e2"],
    "customers": ["missing_entity"],
}
_SHORT_TARGET = pd.DataFrame({"return_1d": [0.01] * 10})
_NO_RETURN = pd.DataFrame({"x": [1.0] * 50})


def _matches(result: dict, case: str) -> bool:
    if case == "defaults":
        return result == _DEFAULTS
    expected = dict(_DEFAULTS)
    expected["competitors"] = 2.8
    expected["suppliers"] = 0.91
    return result == expected


_CASES = (
    ("defaults", (_TARGET, None, None)),
    ("defaults", (_TARGET, _LINKED, None)),
    ("defaults", (_NO_RETURN, _LINKED, _GROUPS)),
    ("defaults", (_SHORT_TARGET, _LINKED, _GROUPS)),
    ("calibrated", (_TARGET, _LINKED, _GROUPS)),
)


def _case_of(args) -> str:
    """The calibrated case is exactly the full (target, linked, groups) triple."""
    if len(args) == 3 and args[0] is _TARGET and args[1] is _LINKED and args[2] is _GROUPS:
        return "calibrated"
    return "defaults"


CONTAGION_CONTRACT = Contract(
    name="calibrate_group_contagion_weights",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(result, _case_of(args)),
    cases=tuple(case[1] for case in _CASES),
)


def test_the_contagion_contract_holds():
    assert CONTAGION_CONTRACT.check(calibrate_group_contagion_weights) == len(_CASES)
    for case, args in _CASES:
        assert _matches(calibrate_group_contagion_weights(*args), case), case


def test_the_four_default_exits():
    assert calibrate_group_contagion_weights(_TARGET, None, None) == _DEFAULTS
    assert calibrate_group_contagion_weights(_TARGET, _LINKED, None) == _DEFAULTS
    assert calibrate_group_contagion_weights(_NO_RETURN, _LINKED, _GROUPS) == _DEFAULTS
    assert calibrate_group_contagion_weights(_SHORT_TARGET, _LINKED, _GROUPS) == _DEFAULTS


def test_the_calibrated_values_reproduce():
    out = calibrate_group_contagion_weights(_TARGET, _LINKED, _GROUPS)
    assert out["competitors"] == 2.8
    assert out["suppliers"] == 0.91
    # the missing entity's group keeps its default
    assert out["customers"] == 1.1
    assert out["parent_companies"] == 2.8
    assert out["subsidiaries"] == 2.3


def test_the_result_is_stable():
    a = calibrate_group_contagion_weights(_TARGET, _LINKED, _GROUPS)
    b = calibrate_group_contagion_weights(_TARGET, _LINKED, _GROUPS)
    assert a == b


def test_the_contract_refuses_the_wrong_default_mutation():
    def wrong_defaults(target_cache, linked_caches=None, entity_groups=None):
        """Bad: the default competitor weight is 1.5 instead of 1.0."""
        if not linked_caches or not entity_groups:
            d = dict(_DEFAULTS)
            d["competitors"] = 1.5
            return d
        return calibrate_group_contagion_weights(target_cache, linked_caches, entity_groups)

    got = wrong_defaults(_TARGET, None, None)
    assert got["competitors"] != 1.0
    try:
        CONTAGION_CONTRACT.check(wrong_defaults)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a wrong default weight.
        pass
    else:
        raise AssertionError("the clause accepted a wrong default weight")


def test_the_contract_refuses_the_uncapped_weight_mutation():
    def uncapped(target_cache, linked_caches=None, entity_groups=None):
        """Bad: maps the tail correlation to [0.5, 5.0] instead of [0.5, 3.0]."""
        if not linked_caches or not entity_groups:
            return dict(_DEFAULTS)
        if "return_1d" not in target_cache.columns:
            return dict(_DEFAULTS)
        target_ret = target_cache["return_1d"].dropna()
        if len(target_ret) < 30:
            return dict(_DEFAULTS)
        result = dict(_DEFAULTS)
        for group, entity_ids in entity_groups.items():
            correlations = []
            for eid in entity_ids:
                if eid not in linked_caches:
                    continue
                peer_cache = linked_caches[eid]
                if "return_1d" not in peer_cache.columns:
                    continue
                peer_ret = peer_cache["return_1d"].dropna()
                aligned = pd.DataFrame({"target": target_ret, "peer": peer_ret}).dropna()
                if len(aligned) < 20:
                    continue
                q10 = aligned["target"].quantile(0.10)
                tail_mask = aligned["target"] <= q10
                if tail_mask.sum() >= 5:
                    tail_corr = float(aligned.loc[tail_mask].corr().iloc[0, 1])
                    if not np.isnan(tail_corr):
                        correlations.append(abs(tail_corr))
            if correlations:
                result[group] = round(0.5 + 4.5 * float(np.mean(correlations)), 2)
        return result

    got = uncapped(_TARGET, _LINKED, _GROUPS)
    assert got["competitors"] != 2.8
    try:
        CONTAGION_CONTRACT.check(uncapped)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the wrong weight mapping.
        pass
    else:
        raise AssertionError("the clause accepted a wrong weight mapping")
