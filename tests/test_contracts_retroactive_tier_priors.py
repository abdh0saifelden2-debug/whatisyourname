"""R463: two-hundred-and-fifty-fifth contract -- `analysis.
retroactive_calibration.calibrate_tier_model_priors`, the GA tier-model priors
calibrated from per-model per-variable RMSE.

The body:

* `forecast_result` None -> **None**; `metrics` empty -> None;
* the default `tier_variables` map: tier1 [cash_ratio, current_ratio,
  free_cash_flow_ttm_asof], tier2 [debt_to_equity_abs, net_debt_to_ebitda,
  interest_coverage], tier3 [volatility_21d, drawdown_252d], tier4 [gross_margin,
  operating_margin, net_margin], tier5 [pe_ratio_calc, ev_to_ebitda,
  revenue_growth_yoy] (a caller-supplied map replaces it);
* the per-model per-variable RMSE lookup keeps only metrics with
  `fitted` True, a non-NaN RMSE and `rmse > 0`; no surviving model -> **None**;
* per tier: for each model with at least one relevant variable,
  `avg_rmse = mean(relevant)` and `inv = 1 / max(avg_rmse, 1e-10)`; a tier with
  any inv gets `{model: round(inv / sum(inv) * n, 3)}` (mean affinity = 1.0);
* a tier with no relevant variable is **absent** from the result; an empty
  result -> None.

Measured and pinned (stub metrics: mA cash_ratio 0.10 / current_ratio 0.20,
mB cash_ratio 0.40 / volatility_21d 0.05, mC gross_margin 0.30):

* the default map -> **{tier1: {mA: 1.455, mB: 0.545}, tier3: {mB: 1.0},
  tier4: {mC: 1.0}}** (tier2 and tier5 absent: no relevant variable);
* a custom `{tierX: [cash_ratio, volatility_21d]}` -> **{tierX: {mA: 1.385,
  mB: 0.615}}**;
* None / empty metrics / all-unfitted / NaN RMSE / zero RMSE -> **None**.

**Discriminating cases:** the four None exits, the normalised weights
(1.455/0.545 and 1.385/0.615), the absent tiers, and the fitted/positive filter.

NOT pinned here: `calibrate_proxy_confidence`, `calibrate_mc_sensitivities`,
`run_retroactive_calibration` and the rest of the module.
"""

from __future__ import annotations

from types import SimpleNamespace

from operator1.analysis.retroactive_calibration import calibrate_tier_model_priors
from operator1.contracts import Contract, ContractViolation

_NAN = float("nan")
_METRICS = [
    SimpleNamespace(model_name="mA", variable="cash_ratio", rmse=0.10, fitted=True),
    SimpleNamespace(model_name="mA", variable="current_ratio", rmse=0.20, fitted=True),
    SimpleNamespace(model_name="mB", variable="cash_ratio", rmse=0.40, fitted=True),
    SimpleNamespace(model_name="mB", variable="volatility_21d", rmse=0.05, fitted=True),
    SimpleNamespace(model_name="mC", variable="gross_margin", rmse=0.30, fitted=True),
]
_FR = SimpleNamespace(metrics=_METRICS)
_CUSTOM = {"tierX": ["cash_ratio", "volatility_21d"]}

_EXPECTED = {
    "tier1": {"mA": 1.455, "mB": 0.545},
    "tier3": {"mB": 1.0},
    "tier4": {"mC": 1.0},
}
_CUSTOM_EXPECTED = {"tierX": {"mA": 1.385, "mB": 0.615}}

_CASES = (
    (None,),
    (SimpleNamespace(metrics=[]),),
    (
        SimpleNamespace(
            metrics=[SimpleNamespace(model_name="m", variable="cash_ratio", rmse=0.1, fitted=False)]
        ),
    ),
    (
        SimpleNamespace(
            metrics=[SimpleNamespace(model_name="m", variable="cash_ratio", rmse=_NAN, fitted=True)]
        ),
    ),
    (
        SimpleNamespace(
            metrics=[SimpleNamespace(model_name="m", variable="cash_ratio", rmse=0.0, fitted=True)]
        ),
    ),
    (_FR,),
    (_FR, _CUSTOM),
)


def _matches(result, fr, tier_variables=None) -> bool:
    if fr is _FR:
        return result == (_CUSTOM_EXPECTED if tier_variables is _CUSTOM else _EXPECTED)
    return result is None


PRIORS_CONTRACT = Contract(
    name="calibrate_tier_model_priors",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(
        result, args[0], args[1] if len(args) > 1 else None
    ),
    cases=_CASES,
)


def test_the_priors_contract_holds():
    assert PRIORS_CONTRACT.check(calibrate_tier_model_priors) == len(_CASES)


def test_the_none_exits():
    assert calibrate_tier_model_priors(None) is None
    assert calibrate_tier_model_priors(SimpleNamespace(metrics=[])) is None
    assert (
        calibrate_tier_model_priors(
            SimpleNamespace(
                metrics=[
                    SimpleNamespace(model_name="m", variable="cash_ratio", rmse=0.1, fitted=False)
                ]
            )
        )
        is None
    )
    assert (
        calibrate_tier_model_priors(
            SimpleNamespace(
                metrics=[
                    SimpleNamespace(model_name="m", variable="cash_ratio", rmse=_NAN, fitted=True)
                ]
            )
        )
        is None
    )
    assert (
        calibrate_tier_model_priors(
            SimpleNamespace(
                metrics=[
                    SimpleNamespace(model_name="m", variable="cash_ratio", rmse=0.0, fitted=True)
                ]
            )
        )
        is None
    )


def test_the_default_tier_priors_reproduce():
    out = calibrate_tier_model_priors(_FR)
    assert out == _EXPECTED
    assert out["tier1"]["mA"] == 1.455
    assert out["tier1"]["mB"] == 0.545
    # tier2 and tier5 have no relevant variable -> absent
    assert "tier2" not in out
    assert "tier5" not in out


def test_the_custom_tier_map():
    assert calibrate_tier_model_priors(_FR, _CUSTOM) == _CUSTOM_EXPECTED


def test_the_contract_refuses_the_unnormalised_mutation():
    def unnormalised(forecast_result, tier_variables=None):
        """Bad: uses the raw inverse RMSE instead of the normalised weight * n."""
        if forecast_result is None:
            return None
        metrics = getattr(forecast_result, "metrics", [])
        if not metrics:
            return None
        if tier_variables is None:
            tier_variables = {
                "tier1": ["cash_ratio", "current_ratio", "free_cash_flow_ttm_asof"],
                "tier2": ["debt_to_equity_abs", "net_debt_to_ebitda", "interest_coverage"],
                "tier3": ["volatility_21d", "drawdown_252d"],
                "tier4": ["gross_margin", "operating_margin", "net_margin"],
                "tier5": ["pe_ratio_calc", "ev_to_ebitda", "revenue_growth_yoy"],
            }
        import math

        import numpy as np

        model_var_rmse: dict[str, dict[str, float]] = {}
        for m in metrics:
            if m.fitted and not math.isnan(m.rmse) and m.rmse > 0:
                model_var_rmse.setdefault(m.model_name, {})[m.variable] = m.rmse
        if not model_var_rmse:
            return None
        result: dict[str, dict[str, float]] = {}
        all_models = list(model_var_rmse.keys())
        for tier, variables in tier_variables.items():
            tier_inv: dict[str, float] = {}
            for model in all_models:
                var_rmses = model_var_rmse.get(model, {})
                relevant = [var_rmses[v] for v in variables if v in var_rmses]
                if relevant:
                    tier_inv[model] = 1.0 / max(float(np.mean(relevant)), 1e-10)
            if tier_inv:
                # MUTATION: no normalisation by total*n
                result[tier] = {m: round(w, 3) for m, w in tier_inv.items()}
        return result if result else None

    got = unnormalised(_FR)
    assert got != _EXPECTED
    try:
        PRIORS_CONTRACT.check(unnormalised)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unnormalised weights.
        pass
    else:
        raise AssertionError("the clause accepted unnormalised weights")


def test_the_contract_refuses_the_unfitted_included_mutation():
    def include_unfitted(forecast_result, tier_variables=None):
        """Bad: keeps unfitted models (drops the `fitted` check)."""
        if forecast_result is None:
            return None
        metrics = getattr(forecast_result, "metrics", [])
        if not metrics:
            return None
        if tier_variables is None:
            tier_variables = {
                "tier1": ["cash_ratio", "current_ratio", "free_cash_flow_ttm_asof"],
                "tier2": ["debt_to_equity_abs", "net_debt_to_ebitda", "interest_coverage"],
                "tier3": ["volatility_21d", "drawdown_252d"],
                "tier4": ["gross_margin", "operating_margin", "net_margin"],
                "tier5": ["pe_ratio_calc", "ev_to_ebitda", "revenue_growth_yoy"],
            }
        import math

        import numpy as np

        model_var_rmse: dict[str, dict[str, float]] = {}
        for m in metrics:
            if not math.isnan(m.rmse) and m.rmse > 0:  # MUTATION: fitted ignored
                model_var_rmse.setdefault(m.model_name, {})[m.variable] = m.rmse
        if not model_var_rmse:
            return None
        result: dict[str, dict[str, float]] = {}
        all_models = list(model_var_rmse.keys())
        for tier, variables in tier_variables.items():
            tier_inv: dict[str, float] = {}
            for model in all_models:
                var_rmses = model_var_rmse.get(model, {})
                relevant = [var_rmses[v] for v in variables if v in var_rmses]
                if relevant:
                    tier_inv[model] = 1.0 / max(float(np.mean(relevant)), 1e-10)
            if tier_inv:
                total = sum(tier_inv.values())
                n = len(tier_inv)
                result[tier] = {m: round(w / total * n, 3) for m, w in tier_inv.items()}
        return result if result else None

    frame = SimpleNamespace(
        metrics=[
            SimpleNamespace(model_name="mA", variable="cash_ratio", rmse=0.10, fitted=True),
            SimpleNamespace(model_name="mB", variable="cash_ratio", rmse=0.20, fitted=False),
        ]
    )
    real = calibrate_tier_model_priors(frame)
    got = include_unfitted(frame)
    assert real == {"tier1": {"mA": 1.0}}
    assert "mB" in got["tier1"]
    assert got != real
