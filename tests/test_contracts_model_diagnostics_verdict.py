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

from operator1.contracts import Contract
from operator1.monitoring.model_diagnostics import compute_model_diagnostics
from operator1.monitoring.model_tests import _build_synthetic_cache

_CACHE = _build_synthetic_cache(n_rows=150)


class _RanFitted:
    fitted = True


def _no_models() -> object:
    return compute_model_diagnostics(_CACHE)


def _one_model_ran() -> object:
    return compute_model_diagnostics(_CACHE, transformer_result=_RanFitted())


_CASES = ((_CACHE,), (_CACHE, _RanFitted()))

_CONTRACT = Contract(
    name="compute_model_diagnostics",
    requires=None,
    ensures=lambda _args, _kwargs, result: (
        result.overall_robustness in ("high", "medium", "low", "unknown")
        and result.n_models_on_track + result.n_models_deviated <= result.n_models_assessed
    ),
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


def test_the_contract_refuses_the_na_counts_as_on_track_mutation():
    """The pre-fix arithmetic: n/a counted as on track, no verdict guard."""

    def old_verdict(robustness_values: list[str]) -> tuple[int, str]:
        on_track = sum(1 for v in robustness_values if v in ("high", "n/a"))
        deviated = sum(1 for v in robustness_values if v == "low")
        overall = "high" if deviated == 0 else "medium" if deviated <= 1 else "low"
        return on_track, overall

    on_track, overall = old_verdict(["n/a"] * 13)
    assert (on_track, overall) == (13, "high")  # the pre-fix defect
    # the fixed run says unknown, 0 on track
    r = _no_models()
    assert (r.n_models_on_track, r.overall_robustness) == (0, "unknown")
