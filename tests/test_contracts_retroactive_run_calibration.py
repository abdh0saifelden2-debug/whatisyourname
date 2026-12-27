"""R464: two-hundred-and-fifty-sixth contract -- `analysis.
retroactive_calibration.run_retroactive_calibration`, the Category-D
calibration orchestrator.

The body builds a `RetroactiveCalibratedParams()` and fills it group by group,
each in its own try/except (a failing group is logged and skipped, not fatal):

* **D1** `calibrate_sector_strategicness(sector, linked_caches, target_profile)`
  -> `sector_strategicness`, `n_calibrated += 1`, `methods_used["D1"] =
  "market_composition"` (always succeeds: it falls back to the static baseline);
* **D2** `calibrate_group_contagion_weights(cache, linked_caches,
  entity_groups)` -> `group_contagion_weights`, `n_calibrated += 1`,
  `methods_used["D2"] = "tail_correlation"`;
* **D4** `calibrate_regime_affinities(walk_forward_result)` -> only when truthy:
  `regime_model_affinities`, `n_calibrated += 1`, `methods_used["D4"] =
  "walk_forward_mode_scores"`;
* **D5** `calibrate_tier_model_priors(forecast_result)` -> only when truthy:
  `tier_model_priors`, `n_calibrated += 1`, `methods_used["D5"] =
  "forward_pass_rmse"`;
* **D6** `calibrate_proxy_confidence(cache)` -> only when truthy:
  `proxy_confidence`, `n_calibrated += 1`, `methods_used["D6"] =
  "source_confidence_propagation"`;
* **D9** `calibrate_mc_sensitivities(sobol_result, cache)` -> only when truthy:
  `mc_variable_sensitivities`, `n_calibrated += 1`, `methods_used["D9"] =
  "sobol_first_order"`.

Measured and pinned:

* a minimal 2-row frame, no linked caches, no results -> **n_calibrated 2**,
  `methods_used == {D1: market_composition, D2: tail_correlation}`,
  `sector_strategicness` = the 17-entry static baseline (defense 1.0 ...
  consumer discretionary 0.15), `group_contagion_weights` = the 8-entry default
  dict, and D4/D5/D6/D9 fields None;
* the full input set (60-row cache, one linked peer, `{competitors: [e1]}`,
  a 2-score walk-forward, a 1-metric forecast, `sector="technology"`) ->
  **n_calibrated 5**, `methods_used` keys D1/D2/D4/D5/D6,
  `regime_model_affinities == {mA: {normal: 2.5, crisis: 0.625}}`,
  `tier_model_priors == {tier1: {mA: 1.0}}`, `proxy_confidence` not None,
  `mc_variable_sensitivities` None (no sobol result).

**Discriminating cases:** the n_calibrated count (2 vs 5), the methods_used key
set, the D4/D5 affinity/prior values, and the truthy-only attachment (a None
result does not increment the count).

NOT pinned here: the individual calibrators (R461-R463 and the rest).
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd

from operator1.analysis.retroactive_calibration import run_retroactive_calibration
from operator1.contracts import Contract, ContractViolation

_MINIMAL = pd.DataFrame({"x": [1.0, 2.0]})
_IDX = pd.RangeIndex(60)
_CACHE = pd.DataFrame(
    {
        "return_1d": np.random.default_rng(3).normal(0, 0.01, 60),
        "total_equity": np.linspace(100, 200, 60),
        "revenue": np.linspace(50, 100, 60),
    },
    index=_IDX,
)
_LINKED = {
    "e1": pd.DataFrame({"return_1d": np.random.default_rng(4).normal(0, 0.01, 60)}, index=_IDX)
}
_GROUPS = {"competitors": ["e1"]}
_WF = SimpleNamespace(
    mode_scores=[
        SimpleNamespace(model_name="mA", survival_mode="normal", mae=0.1),
        SimpleNamespace(model_name="mA", survival_mode="crisis", mae=0.4),
    ]
)
_FR = SimpleNamespace(
    metrics=[SimpleNamespace(model_name="mA", variable="cash_ratio", rmse=0.1, fitted=True)]
)
_PROFILE = {"sector": "technology"}

_STATIC_KEYS = {
    "defense",
    "aerospace & defense",
    "energy",
    "oil & gas",
    "banking",
    "financial services",
    "utilities",
    "telecom",
    "telecommunications",
    "transportation",
    "healthcare",
    "pharmaceuticals",
    "insurance",
    "technology",
    "consumer electronics",
    "retail",
    "consumer discretionary",
}
_CONTAGION_KEYS = {
    "parent_companies",
    "subsidiaries",
    "competitors",
    "suppliers",
    "customers",
    "financial_institutions",
    "logistics",
    "regulators",
}


def _matches(result, case: str) -> bool:
    if case == "minimal":
        return (
            result.n_calibrated == 2
            and result.methods_used == {"D1": "market_composition", "D2": "tail_correlation"}
            and set(result.sector_strategicness) == _STATIC_KEYS
            and result.sector_strategicness["defense"] == 1.0
            and set(result.group_contagion_weights) == _CONTAGION_KEYS
            and result.group_contagion_weights["parent_companies"] == 2.8
            and result.regime_model_affinities is None
            and result.tier_model_priors is None
            and result.proxy_confidence is None
            and result.mc_variable_sensitivities is None
        )
    return (
        result.n_calibrated == 5
        and set(result.methods_used) == {"D1", "D2", "D4", "D5", "D6"}
        and result.regime_model_affinities == {"mA": {"normal": 2.5, "crisis": 0.625}}
        and result.tier_model_priors == {"tier1": {"mA": 1.0}}
        and result.proxy_confidence is not None
        and result.mc_variable_sensitivities is None
    )


_CASES = (
    (_MINIMAL,),
    (_CACHE, _LINKED, _GROUPS, _WF, _FR, None, _PROFILE),
)


def _case_of(args) -> str:
    return "full" if len(args) > 1 else "minimal"


RUN_CONTRACT = Contract(
    name="run_retroactive_calibration",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(result, _case_of(args)),
    cases=_CASES,
)


def test_the_run_contract_holds():
    assert RUN_CONTRACT.check(run_retroactive_calibration) == len(_CASES)


def test_the_minimal_run():
    r = run_retroactive_calibration(_MINIMAL)
    assert r.n_calibrated == 2
    assert r.methods_used == {"D1": "market_composition", "D2": "tail_correlation"}
    assert r.sector_strategicness["defense"] == 1.0
    assert r.group_contagion_weights["parent_companies"] == 2.8
    assert r.regime_model_affinities is None
    assert r.tier_model_priors is None
    assert r.proxy_confidence is None
    assert r.mc_variable_sensitivities is None


def test_the_full_run():
    r = run_retroactive_calibration(_CACHE, _LINKED, _GROUPS, _WF, _FR, None, _PROFILE)
    assert r.n_calibrated == 5
    assert set(r.methods_used) == {"D1", "D2", "D4", "D5", "D6"}
    assert r.regime_model_affinities == {"mA": {"normal": 2.5, "crisis": 0.625}}
    assert r.tier_model_priors == {"tier1": {"mA": 1.0}}
    assert r.proxy_confidence is not None
    assert r.mc_variable_sensitivities is None


def test_the_contract_refuses_the_double_count_mutation():
    def double_count(cache, *args, **kwargs):
        """Bad: counts each calibrated group twice."""
        r = run_retroactive_calibration(cache, *args, **kwargs)
        r.n_calibrated = r.n_calibrated * 2
        return r

    got = double_count(_MINIMAL)
    assert got.n_calibrated != 2
    try:
        RUN_CONTRACT.check(double_count)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the wrong count.
        pass
    else:
        raise AssertionError("the clause accepted a wrong count")


def test_the_contract_refuses_the_missing_method_key_mutation():
    def drop_method(cache, *args, **kwargs):
        """Bad: records D2 under a different key."""
        r = run_retroactive_calibration(cache, *args, **kwargs)
        if "D2" in r.methods_used:
            r.methods_used["D2x"] = r.methods_used.pop("D2")
        return r

    got = drop_method(_MINIMAL)
    assert "D2" not in got.methods_used
    try:
        RUN_CONTRACT.check(drop_method)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the renamed method key.
        pass
    else:
        raise AssertionError("the clause accepted a renamed method key")
