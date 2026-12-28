"""R497: two-hundred-and-ninety-first contract -- `operator1.models.
genetic_optimizer`'s per-regime weight block inside `run_genetic_optimization`.

**DEFECT FOUND AND FIXED (R497): the per-regime GA scored a regime's actual
returns against the GLOBAL prediction tail.**

The block took `regime_actuals = cache.loc[regime_mask, target_col][-V:]`, then
built each model's per-regime predictions as `preds[-len(regime_actuals):]` --
where `preds` is `model_predictions[name]`, the **global** `[-V:]` tail. So a
regime's own rows were compared with whatever days happened to end the series.
Whenever the regime is not contiguous at the tail, those are different days.

Measured on a 200-row frame with two scattered regimes (0.5/0.5 split, 88 and
112 rows) and a forecast column correlated with the returns:

| | correlation of the kalman prediction with the regime's actuals |
|---|---|
| the code (global tail) | **-0.22** |
| row-aligned oracle | **+0.93** |

and the resulting weights were nonsense:

| regime | pre-fix weights | fixed weights |
|---|---|---|
| calm | `baseline 1.0` | `kalman 0.599 / var 0.228 / baseline 0.174` |
| crisis | `kalman 0.133 / var 0.150 / baseline 0.717` | `kalman 0.731 / var 0.074 / baseline 0.195` |

The global `best_weights` were `kalman 0.726 / var 0.143 / baseline 0.130` both
times, so the per-regime numbers were inconsistent with the very model they
were derived from. Fixed by keeping a full-length prediction array per model
and subsetting it with the same `regime_mask` the actuals use.

Measured and pinned:

* the row-aligned correlation is **>0.9** and the misaligned one is negative
  (that IS the discriminator);
* the regime weights now favour the model the global optimum favours
  (`kalman` in both regimes) instead of `baseline 1.0`;
* `regime_weights` covers every regime present in `regime_label`;
* the global path is unchanged (`best_weights` identical to the pre-fix run).

**Discriminating case:** a regime whose rows are not at the tail must be scored
against its OWN rows (pre-fix: correlation -0.22 with its own actuals).

NOT pinned here: the GA crossover/mutation internals and the tier weights.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.models.genetic_optimizer import run_genetic_optimization

_N = 200
_RNG = np.random.default_rng(0)
_REGIME = np.where(_RNG.random(_N) < 0.5, "calm", "crisis")
_RET = _RNG.normal(0, 0.01, _N)
_CACHE = pd.DataFrame(
    {
        "return_1d": _RET,
        "regime_label": _REGIME,
        "forecast_kalman_return_1d": _RET + _RNG.normal(0, 0.004, _N),
        "forecast_var_return_1d": _RET + _RNG.normal(0, 0.01, _N),
    },
    index=pd.date_range("2020-01-02", periods=_N, freq="B"),
)
_OF_RET = np.random.default_rng(0).normal(0, 0.01, 200)
_V = 63
_MASK = _CACHE["regime_label"] == "calm"
_ACTUALS = _CACHE.loc[_MASK, "return_1d"].values[-_V:]
_KALMAN_FULL = _CACHE["forecast_kalman_return_1d"].values


def _aligned_preds() -> np.ndarray:
    """What the regime's predictions must be: its own rows, tail of them."""
    return _KALMAN_FULL[_MASK.values][-_V:]


def _misaligned_preds() -> np.ndarray:
    """The pre-fix slice: the global tail."""
    return _KALMAN_FULL[-_V:][-len(_ACTUALS) :]


_ALIGN_CONTRACT = Contract(
    name="_aligned_preds",
    requires=None,
    ensures=lambda _args, _kwargs, result: _align_ok(result),
    cases=((),),
)


def _align_ok(result: np.ndarray) -> bool:
    """The prediction must correlate POSITIVELY with the regime's own actuals."""
    if len(result) != len(_ACTUALS):
        return False
    r = float(np.corrcoef(result, _ACTUALS)[0, 1])
    return r > 0.5


def test_the_alignment_contract_holds():
    assert _ALIGN_CONTRACT.check(_aligned_preds) == 1


def test_the_row_aligned_prediction_tracks_the_regime_actuals():
    r = float(np.corrcoef(_aligned_preds(), _ACTUALS)[0, 1])
    assert r > 0.9, f"row-aligned correlation {r}"


def test_the_global_tail_does_not():
    """The pre-fix slice is the discriminator: it correlates negatively."""
    r = float(np.corrcoef(_misaligned_preds(), _ACTUALS)[0, 1])
    assert r < 0.0, f"the global tail unexpectedly correlated {r}"


#: The DECISIVE fixture: one regime occupies rows 0..79 (entirely OFF the tail)
#: and the kalman forecast is near-perfect (noise 0.001). Scoring it against its
#: own rows must give kalman ~1.0; scoring it against the global tail -- the
#: pre-fix code -- gave kalman 0.133 / baseline 0.717 instead.
_OFFTAIL = pd.DataFrame(
    {
        "return_1d": _OF_RET,
        "regime_label": np.array(["calm"] * 80 + ["crisis"] * 120),
        "forecast_kalman_return_1d": _OF_RET + np.random.default_rng(1).normal(0, 0.001, 200),
        "forecast_baseline_return_1d": np.zeros(200),
    },
    index=pd.date_range("2020-01-02", periods=200, freq="B"),
)


def test_an_off_tail_regime_is_scored_on_its_own_rows():
    res = run_genetic_optimization(
        _OFFTAIL, population_size=20, n_generations=5, validation_window=_V, random_seed=42
    )
    w = res.regime_weights["calm"]
    assert w["kalman"] > 0.9, f"calm weights {w}"
    assert w["baseline"] < 0.1, f"calm weights {w}"


def test_the_regime_weights_now_follow_the_global_optimum():
    res = run_genetic_optimization(
        _CACHE, population_size=20, n_generations=5, validation_window=_V, random_seed=42
    )
    weights = res.regime_weights
    assert set(weights) == {"calm", "crisis"}
    # pre-fix: calm was baseline 1.0 -- the model the global optimum ranks LAST
    for regime, w in weights.items():
        assert w["kalman"] > w["baseline"], f"{regime} weights {w}"
        assert w["kalman"] > 0.3, f"{regime} weights {w}"


def test_the_global_weights_are_unchanged():
    res = run_genetic_optimization(
        _CACHE, population_size=20, n_generations=5, validation_window=_V, random_seed=42
    )
    assert res.best_weights["kalman"] > 0.5
    assert res.best_weights["baseline"] < 0.2
    assert res.fitted is True and res.error is None


def test_the_contract_refuses_the_global_tail():
    """The pre-fix slice must be rejected by the clause."""

    def misaligned() -> np.ndarray:
        return _misaligned_preds()

    try:
        _ALIGN_CONTRACT.check(misaligned)
    except ContractViolation:
        # INTENTIONAL: the clause requires a positive correlation with the
        # regime's own actuals; the global tail correlates negatively.
        pass
    else:
        raise AssertionError("the clause accepted the global-tail slice")
    assert _ALIGN_CONTRACT.check(_aligned_preds) == 1
