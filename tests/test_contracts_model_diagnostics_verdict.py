"""R513: three-hundred-and-seventh contract -- `operator1.monitoring.model_diagnostics.
compute_model_diagnostics` overall verdict.

**DEFECT FOUND AND FIXED (R513): a run where EVERY model was `not_run` reported
"Overall Model Robustness: HIGH (13/13 models on track, 0 deviated)".**

The counting block treated `n/a` (the verdict for a model that did not run, or
was not expected to run) as "on track":

    on_track = sum(1 for m in comparisons.values() if m.get("robustness") in ("high", "n/a"))
    ...
    if deviated == 0:
        result.overall_robustness = "high"

Measured pre-fix on a synthetic cache with no model results at all:

    overall_robustness = "high", n_models_on_track = 13 / 13, deviated = 0
    report line: **Overall Model Robustness: HIGH** (13/13 models on track, 0 deviated)

So a pipeline run in which no model produced anything was reported as fully
robust. Fixed: `on_track` counts only models that actually ran and matched
(`high`); a `medium` verdict also counts as having run; and the overall verdict is
`"unknown"` when no model ran.

Measured and pinned after the fix:

| case | pre-fix | fixed |
|---|---|---|
| no model results | HIGH, 13/13 on track | **unknown, 0/13** |
| one model ran and fitted | high, 1/13 | high, 1/13 |

The report's badge map already renders an unknown verdict as `UNKNOWN`.

**Discriminating case:** the all-not-run run must not claim HIGH.

NOT pinned here: the per-model expected/actual comparisons themselves (the
existing `tests/test_contracts_model_diagnostics.py` pins the data
characteristics).
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation
from operator1.monitoring.model_diagnostics import ModelDiagnosticsResult, compute_model_diagnostics
from operator1.monitoring.model_tests import _build_synthetic_cache

_CACHE = _build_synthetic_cache(n_rows=150)


class _RanFitted:
    fitted = True


def _no_models() -> object:
    return compute_model_diagnostics(_CACHE)


def _one_model_ran() -> object:
    return compute_model_diagnostics(_CACHE, transformer_result=_RanFitted())


_CASES = ((_CACHE,), (_CACHE, _RanFitted()))


def _ensures_verdict(_args, _kwargs, result) -> bool:
    """The rule of the verdict, as a clause (Rattle: what the function ENSURES).

    A model's `robustness` is one of high / medium / low / n-a. `n-a` means it did
    NOT run, so:

      * on_track counts ONLY `high` -- a model that did not run is not on track;
      * deviated counts `low`;
      * the overall verdict is `unknown` when NO model ran at all;
      * otherwise: 0 deviated -> high, 1 -> medium, 2+ -> low.
    """
    if result.n_models_on_track + result.n_models_deviated > result.n_models_assessed:
        return False
    verdicts = [m.get("robustness") for m in result.models.values()]
    on_track = sum(1 for v in verdicts if v == "high")
    deviated = sum(1 for v in verdicts if v == "low")
    ran = sum(1 for v in verdicts if v in ("high", "medium", "low"))
    if result.n_models_on_track != on_track or result.n_models_deviated != deviated:
        return False
    if ran == 0:
        return result.overall_robustness == "unknown"
    expected = "high" if deviated == 0 else "medium" if deviated <= 1 else "low"
    return result.overall_robustness == expected


_CONTRACT = Contract(
    name="compute_model_diagnostics",
    requires=None,
    ensures=_ensures_verdict,
    cases=_CASES,
)


def test_the_contract_holds():
    assert _CONTRACT.check(compute_model_diagnostics) == len(_CASES)


def test_no_model_ran_does_not_claim_high_robustness():
    """The discriminator: pre-fix this was `high` with 13/13 on track."""
    r = _no_models()
    assert r.overall_robustness == "unknown"
    assert r.n_models_on_track == 0
    assert r.n_models_deviated == 0
    assert r.n_models_assessed == 13


def test_a_not_run_model_is_not_counted_as_on_track():
    r = _no_models()
    assert all(m.get("robustness") == "n/a" for m in r.models.values())
    assert r.n_models_on_track == 0


def test_a_model_that_ran_still_reports_high():
    r = _one_model_ran()
    assert r.overall_robustness == "high"
    assert r.n_models_on_track == 1
    assert r.n_models_deviated == 0


def test_on_track_is_never_more_than_assessed():
    for r in (_no_models(), _one_model_ran()):
        assert r.n_models_on_track + r.n_models_deviated <= r.n_models_assessed


def test_the_report_line_says_unknown_when_nothing_ran():
    from operator1.report.report_generator import _build_model_diagnostics_section

    r = _no_models()
    line = _build_model_diagnostics_section({"model_diagnostics": r.to_dict()}).splitlines()[0]
    assert "UNKNOWN" in line
    assert "HIGH" not in line


def test_the_simple_model_cards_carry_the_model_key():
    """R513 second defect: `model_name` was accepted and never read, so the three
    `_compare_simple_model` cards had no `model` key while the other ten do."""
    r = _no_models()
    for key in ("transformer", "particle_filter", "recursive_aggregator"):
        assert r.models[key].get("model") == key
    # the ten _expected_* cards already carried it
    assert r.models["forecasting"].get("model") == "forecasting"
    assert r.models["regime_detector"].get("model") == "regime_detector"


def test_the_contract_refuses_a_body_that_counts_na_as_on_track():
    """Rattle's second rule: break the body on purpose and the CLAUSE must refuse it.

    The broken body reproduces the pre-fix arithmetic -- `n/a` counted as on track,
    no verdict guard -- and is fed the same inputs. The clause (not a value assert)
    must raise ContractViolation on it.
    """
    real = _no_models()

    def broken_body(_cache):
        # pre-fix counting: n/a is "on track", and deviated == 0 -> "high"
        verdicts = [m.get("robustness") for m in real.models.values()]
        on_track = sum(1 for v in verdicts if v in ("high", "n/a"))
        deviated = sum(1 for v in verdicts if v == "low")
        overall = "high" if deviated == 0 else "medium" if deviated <= 1 else "low"
        return ModelDiagnosticsResult(
            available=True,
            models=real.models,
            overall_robustness=overall,
            n_models_assessed=len(verdicts),
            n_models_on_track=on_track,
            n_models_deviated=deviated,
        )

    # the broken body is NOT refused by the value assertions alone -- it IS refused
    # by the clause, which is the point of the Rattle rule.
    try:
        _CONTRACT.check(broken_body)
    except ContractViolation as exc:
        # INTENTIONAL: the raise IS the evidence; assert its text so it is not a swallow.
        assert "ensures violated" in str(exc)
    else:
        raise AssertionError("the clause accepted a broken body: n/a counted as on track")

    # the real body passes the same clause
    assert _CONTRACT.check(compute_model_diagnostics) == len(_CASES)


def test_the_contract_refuses_a_body_without_the_no_verdict_guard():
    """A second broken body: counts fixed, but `unknown` guard dropped."""

    def broken_body(_cache):
        real = _no_models()
        return ModelDiagnosticsResult(
            available=True,
            models=real.models,
            overall_robustness="high",  # deviated == 0 -> high, no ran==0 guard
            n_models_assessed=real.n_models_assessed,
            n_models_on_track=0,
            n_models_deviated=0,
        )

    try:
        _CONTRACT.check(broken_body)
    except ContractViolation as exc:
        # INTENTIONAL: the raise IS the evidence; assert its text so it is not a swallow.
        assert "ensures violated" in str(exc)
    else:
        raise AssertionError("the clause accepted a body with no no-verdict guard")
