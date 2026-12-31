"""R521: three-hundred-and-fourteenth contract -- `stage7_integration.run_7_3_diagnostics`
must forward the three result objects stage 6 produced.

**DEFECT FOUND AND FIXED (R521): three diagnostic cards always reported `not_run`
because the call site dropped three of the eleven result arguments, and that
alone drove `overall_robustness` to `low` where the same state scores `high`.**

`compute_model_diagnostics` takes eleven arguments. `run_7_3_diagnostics` passed
eight: it never forwarded `transformer_result`, `particle_filter_result` or
`recursive_result`, though stage 6 populates all three
(`stage6_ensemble.py:42/94/595`, `STAGE_6_SUBSTAGES` runs before
`STAGE_7_SUBSTAGES` in `operator1/stages/runner.py`).

Measured on one 120-row cache with the three results present and healthy:

| | as 7.3 called it (pre-fix) | with the three forwarded |
|---|---|---|
| transformer | `not_run` / low | `ran` / high |
| particle_filter | `not_run` / low | `ran` / high |
| recursive_aggregator | `not_run` / n/a | `ran` / high |
| `overall_robustness` | **low** | **high** |
| `n_models_on_track` | **0** | **3** |

So a run in which all three models succeeded was reported as a run in which
three models did not run -- and the report's overall robustness verdict was wrong
(`low` instead of `high`).

Fixed by forwarding the three state fields at the call site.

Pinned (clause 24 / Rattle): the case table builds a real `PipelineState` with the
three results populated and calls the real `run_7_3_diagnostics`; `ensures`
states the RULE -- every stage-6 result present on the state must appear on its
diagnostic card as anything other than `not_run`, and the card's robustness must
not be `n/a`; the last test substitutes a body that omits the three kwargs (the
pre-fix call) and REQUIRES THE CLAUSE to refuse it.

NOT pinned here: the other eight forwarded results and the card arithmetic
(pinned by R513/R512's model_diagnostics tests).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.pipeline_state import PipelineState
from operator1.stages.stage7_integration import run_7_3_diagnostics

#: the three stage-6 result attributes 7.3 used to drop, and their card keys
_FIELDS = (
    ("transformer_result", "transformer"),
    ("particle_filter_result", "particle_filter"),
    ("recursive_result", "recursive_aggregator"),
)


class _Fitted:
    """A result object that reports it ran (the shape stage 6 produces)."""

    fitted = True
    available = True


def _state(with_results: bool) -> PipelineState:
    idx = pd.bdate_range("2024-01-01", periods=120)
    rng = np.random.default_rng(0)
    state = PipelineState()
    state.cache = pd.DataFrame(
        {
            "close": 100 + rng.normal(size=120).cumsum() * 0.2,
            "return_1d": rng.normal(size=120) * 0.01,
            "revenue": 1e9,
            "total_assets": 5e9,
            "net_income": 1e8,
            "operating_cash_flow": 1e8,
            "cash_ratio": 1.5,
        },
        index=idx,
    )
    if with_results:
        for field_name, _card in _FIELDS:
            setattr(state, field_name, _Fitted())
    return state


def _requires(state) -> bool:
    return isinstance(state, PipelineState) and not state.cache.empty


def _ensures(args, _kwargs, result) -> bool:
    """The RULE, not a shape.

    For every stage-6 result present on the state, its diagnostic card must say
    the model RAN (status is not `not_run`) and carry a real robustness.
    """
    state = args[0]
    diag = state.model_diagnostics_result
    if diag is None or not diag.available:
        return False
    for field_name, card in _FIELDS:
        if getattr(state, field_name, None) is None:
            continue
        entry = diag.models.get(card)
        if entry is None:
            return False
        if entry.get("actual", {}).get("status") == "not_run":
            return False
        if entry.get("robustness") == "n/a":
            return False
    return True


def _contract() -> Contract:
    """A FACTORY, not a module constant.

    The case is a `PipelineState` that the function under test fills IN PLACE, and
    a `Contract` walks the same `cases` tuple on every `.check()` call -- so one
    shared object would hand the next check a state the previous check already
    populated (the R390 order-dependent shape). Build fresh state per check.
    """
    return Contract(
        name="run_7_3_diagnostics",
        requires=_requires,
        ensures=_ensures,
        cases=(_state(True),),
    )


def test_the_contract_holds():
    assert _contract().check(run_7_3_diagnostics) == 1


def test_the_three_stage6_results_reach_their_cards():
    """The discriminator: pre-fix all three cards said `not_run`."""
    state = _state(True)
    run_7_3_diagnostics(state)
    diag = state.model_diagnostics_result
    for _field_name, card in _FIELDS:
        assert diag.models[card]["actual"].get("status") != "not_run"
        assert diag.models[card]["robustness"] == "high"


def test_the_overall_verdict_with_three_healthy_models_is_high():
    """Pre-fix this was `low` with on_track 0."""
    state = _state(True)
    run_7_3_diagnostics(state)
    assert state.model_diagnostics_result.n_models_on_track == 3
    assert state.model_diagnostics_result.overall_robustness == "high"


def test_absent_stage6_results_still_report_not_run():
    """A model that genuinely did not run must still say so."""
    state = _state(False)
    run_7_3_diagnostics(state)
    diag = state.model_diagnostics_result
    for _field_name, card in _FIELDS:
        assert diag.models[card]["actual"].get("status") == "not_run"


def test_the_caller_forwards_every_parameter_it_has_a_state_field_for():
    """Every `compute_model_diagnostics` parameter must be forwarded or null-safe."""
    import inspect

    from operator1.monitoring.model_diagnostics import compute_model_diagnostics

    params = [
        p for p in inspect.signature(compute_model_diagnostics).parameters if p not in ("cache",)
    ]
    source = inspect.getsource(run_7_3_diagnostics)
    for p in params:
        assert f"{p}=" in source, f"7.3 does not forward {p}"


def test_the_contract_refuses_the_pre_fix_call_site():
    """Clause 24 / Rattle: break the body on purpose and the CLAUSE must refuse it.

    The broken body is the pre-fix call: the three stage-6 results omitted.
    """

    def broken_body(state: PipelineState) -> None:
        from operator1.monitoring.model_diagnostics import compute_model_diagnostics

        state.model_diagnostics_result = compute_model_diagnostics(
            state.cache,
            forecast_result=state.forecast_result,
            mc_result=state.mc_result,
            copula_result=state.copula_result,
            granger_result=state.granger_result,
            cycle_result=state.cycle_result,
            dtw_result=state.dtw_result,
            conformal_result=state.conformal_result,
        )

    try:
        _contract().check(broken_body)
    except ContractViolation as exc:
        # INTENTIONAL: the raise IS the evidence.
        assert "ensures violated" in str(exc)
    else:
        raise AssertionError("the clause accepted a call site that drops the stage-6 results")
