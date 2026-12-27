"""R462: two-hundred-and-fifty-fourth contract -- `analysis.
retroactive_calibration.calibrate_regime_affinities`, the regime-model affinity
calibration from walk-forward mode scores.

The body:

* `walk_forward_result` None -> **None**;
* `mode_scores` missing or falsy -> **None**;
* groups MAE by (model, mode) and by model, **skipping NaN MAE rows**;
  if no model survived -> **None**;
* per model: `overall_mae = mean(all its MAEs)`; a model with `overall_mae <
  1e-10` is **skipped**; else per mode
  `aff = overall_mae / max(mode_mae, 1e-10)` and
  `affinity = round(max(0.3, min(3.0, aff)), 3)` (lower mode MAE = higher
  affinity, clamped to [0.3, 3.0]);
* returns the affinities dict, or **None** when empty.

Measured and pinned (stub score objects with model_name/survival_mode/mae):

* None / no mode_scores / empty / all-NaN MAE -> **None**;
* the seeded set (modelA normal 0.10/0.12, crisis 0.40/0.40; modelB normal
  0.30, crisis 0.05/0.07; modelC normal NaN) ->
  **{modelA: {normal: 2.318, crisis: 0.637}, modelB: {normal: 0.467, crisis:
  2.333}}** (modelC skipped: only a NaN MAE);
* a model with overall MAE 0.0 -> skipped, so the result is **None**.

**Discriminating cases:** the four None exits, the clamped affinity values, the
NaN-MAE skip and the zero-overall skip.

NOT pinned here: `calibrate_tier_model_priors`, `run_retroactive_calibration`
and the rest of the module.
"""

from __future__ import annotations

from types import SimpleNamespace

from operator1.analysis.retroactive_calibration import calibrate_regime_affinities
from operator1.contracts import Contract, ContractViolation

_NAN = float("nan")
_SCORES = [
    SimpleNamespace(model_name="modelA", survival_mode="normal", mae=0.10),
    SimpleNamespace(model_name="modelA", survival_mode="normal", mae=0.12),
    SimpleNamespace(model_name="modelA", survival_mode="crisis", mae=0.40),
    SimpleNamespace(model_name="modelA", survival_mode="crisis", mae=0.40),
    SimpleNamespace(model_name="modelB", survival_mode="normal", mae=0.30),
    SimpleNamespace(model_name="modelB", survival_mode="crisis", mae=0.05),
    SimpleNamespace(model_name="modelB", survival_mode="crisis", mae=0.07),
    SimpleNamespace(model_name="modelC", survival_mode="normal", mae=_NAN),
]
_ALL_NAN = [SimpleNamespace(model_name="m", survival_mode="normal", mae=_NAN)]
_ZERO = [SimpleNamespace(model_name="mz", survival_mode="normal", mae=0.0)]
_WF = SimpleNamespace(mode_scores=_SCORES)
# A frame where the raw affinity exceeds 3.0: overall mean = 0.505, the normal
# mode mean = 0.01 -> raw 50.5, clamped to 3.0.
_CLAMP_WF = SimpleNamespace(
    mode_scores=[
        SimpleNamespace(model_name="m", survival_mode="normal", mae=0.01),
        SimpleNamespace(model_name="m", survival_mode="crisis", mae=1.0),
    ]
)

_EXPECTED = {
    "modelA": {"normal": 2.318, "crisis": 0.637},
    "modelB": {"normal": 0.467, "crisis": 2.333},
}

_CASES = (
    (None,),
    (SimpleNamespace(mode_scores=None),),
    (SimpleNamespace(mode_scores=[]),),
    (SimpleNamespace(mode_scores=_ALL_NAN),),
    (_WF,),
    (SimpleNamespace(mode_scores=_ZERO),),
    (_CLAMP_WF,),
)


def _matches(result, wf) -> bool:
    if wf is _WF:
        return result == _EXPECTED
    if wf is _CLAMP_WF:
        return result == {"m": {"normal": 3.0, "crisis": 0.505}}
    return result is None


AFFINITY_CONTRACT = Contract(
    name="calibrate_regime_affinities",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(result, args[0]),
    cases=_CASES,
)


def test_the_affinity_contract_holds():
    assert AFFINITY_CONTRACT.check(calibrate_regime_affinities) == len(_CASES)


def test_the_none_exits():
    assert calibrate_regime_affinities(None) is None
    assert calibrate_regime_affinities(SimpleNamespace(mode_scores=None)) is None
    assert calibrate_regime_affinities(SimpleNamespace(mode_scores=[])) is None
    assert calibrate_regime_affinities(SimpleNamespace(mode_scores=_ALL_NAN)) is None


def test_the_affinity_values_reproduce():
    out = calibrate_regime_affinities(_WF)
    assert out == _EXPECTED
    assert out["modelA"]["normal"] == 2.318
    assert out["modelA"]["crisis"] == 0.637
    assert out["modelB"]["normal"] == 0.467
    assert out["modelB"]["crisis"] == 2.333


def test_the_zero_overall_model_is_skipped():
    assert calibrate_regime_affinities(SimpleNamespace(mode_scores=_ZERO)) is None


def test_the_contract_refuses_the_no_clamp_mutation():
    def no_clamp(walk_forward_result):
        """Bad: skips the [0.3, 3.0] clamp so an affinity can exceed 3.0."""
        if walk_forward_result is None:
            return None
        mode_scores = getattr(walk_forward_result, "mode_scores", None)
        if not mode_scores:
            return None
        import math

        import numpy as np

        model_mode_mae: dict[str, dict[str, list[float]]] = {}
        model_all_mae: dict[str, list[float]] = {}
        for score in mode_scores:
            if math.isnan(score.mae):
                continue
            model_mode_mae.setdefault(score.model_name, {}).setdefault(
                score.survival_mode, []
            ).append(score.mae)
            model_all_mae.setdefault(score.model_name, []).append(score.mae)
        if not model_all_mae:
            return None
        affinities = {}
        for model, mode_maes in model_mode_mae.items():
            overall = float(np.mean(model_all_mae[model]))
            if overall < 1e-10:
                continue
            affinities[model] = {}
            for mode, maes in mode_maes.items():
                aff = overall / max(float(np.mean(maes)), 1e-10)
                affinities[model][mode] = round(aff, 3)  # MUTATION: no clamp
        return affinities if affinities else None

    # modelA normal: overall mean = (0.10+0.12+0.40+0.40)/4 = 0.255;
    # normal mode mean = 0.11 -> aff = 2.318 (within clamp). A frame where the
    # raw affinity exceeds 3.0 is needed: one mode far below the overall mean.
    scores = [
        SimpleNamespace(model_name="m", survival_mode="normal", mae=0.01),
        SimpleNamespace(model_name="m", survival_mode="crisis", mae=1.0),
    ]
    wf = SimpleNamespace(mode_scores=scores)
    real = calibrate_regime_affinities(wf)
    got = no_clamp(wf)
    assert real["m"]["normal"] == 3.0  # clamped
    assert got["m"]["normal"] != 3.0
    try:
        AFFINITY_CONTRACT.check(no_clamp)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body without the clamp.
        pass
    else:
        raise AssertionError("the clause accepted a body without the clamp")


def test_the_contract_refuses_the_nan_included_mutation():
    def include_nan(walk_forward_result):
        """Bad: does not skip NaN MAE rows, so modelC gains a NaN affinity."""
        if walk_forward_result is None:
            return None
        mode_scores = getattr(walk_forward_result, "mode_scores", None)
        if not mode_scores:
            return None
        import numpy as np

        model_mode_mae: dict[str, dict[str, list[float]]] = {}
        model_all_mae: dict[str, list[float]] = {}
        for score in mode_scores:
            model_mode_mae.setdefault(score.model_name, {}).setdefault(
                score.survival_mode, []
            ).append(score.mae)
            model_all_mae.setdefault(score.model_name, []).append(score.mae)
        if not model_all_mae:
            return None
        affinities = {}
        for model, mode_maes in model_mode_mae.items():
            overall = float(np.mean(model_all_mae[model]))
            if overall < 1e-10:
                continue
            affinities[model] = {}
            for mode, maes in mode_maes.items():
                aff = overall / max(float(np.mean(maes)), 1e-10)
                affinities[model][mode] = round(max(0.3, min(3.0, aff)), 3)
        return affinities if affinities else None

    got = include_nan(_WF)
    assert "modelC" in got
    try:
        AFFINITY_CONTRACT.check(include_nan)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a NaN-including body.
        pass
    else:
        raise AssertionError("the clause accepted a NaN-including body")
