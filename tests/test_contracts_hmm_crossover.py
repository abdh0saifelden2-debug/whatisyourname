"""R329: ninety-fourth contract -- `_hmm_crossover_threshold`, the regime-mixer
threshold derived from the HMM's emission statistics.

The module docstring states the method: "5. **HMM Emission Crossover** (Rabiner 1989):
regime mixer thresholds derived from the HMM's learned Gaussian emission parameters,
finding the exact value where P(distress|x) = P(healthy|x)." The function docstring
states the guard: "Requires the HMM to have been fitted in Step 5.5 and the metric to be
available in the cache. Returns None if HMM is not fitted or metric not available."

Measured and pinned:

* **`None` unless everything is present**: no detector, `hmm_fitted=False`, no
  `_hmm_model`, a metric not in the cache, no `regime_label` column, fewer than 30
  rows, or fewer than two usable regimes;
* the return is a **float between the worst and best regime means** (never outside);
* **equal variance -> the exact midpoint** `(mu_worst + mu_best) / 2` (measured 1.25 for
  means 0.5 and 2.0);
* **unequal variance -> the documented 60/40 weighted midpoint**
  `0.6 * mu_worst + 0.4 * mu_best`;
* the **direction** comes from the metric: for a lower-is-worse metric the worst regime
  is the one with the **lowest** mean, for `debt_to_equity_abs` the one with the
  **highest** (measured 3.5 for means 1.0 and 6.0).

**The discriminating case is the direction.** A body that always sorts by ascending mean
returns the same midpoint in the equal-variance case (so every shape test passes) and
the same 60/40 blend **when the means are symmetric** -- but the wrong worst regime when
they are not: for `debt_to_equity_abs` with means 1.0 and 6.0 and unequal variances the
blend must be biased toward **6.0** (0.6*6 + 0.4*1 = 4.0), not toward 1.0. The clause
pins the 60/40 weighting against the metric's own worst end.

NOT pinned here: the choice of a 60/40 bias instead of the full quadratic solution (the
code comment says the quadratic "is unstable when variances are similar" -- a modelling
decision), and the 30-row / 10-aligned / 5-per-regime sample floors.
"""

from __future__ import annotations

import types

import numpy as np
import pandas as pd

from operator1.analysis.adaptive_thresholds import _hmm_crossover_threshold
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=100, freq="D")
_LABELS = ["healthy"] * 50 + ["distress"] * 50


def _detector(hmm_fitted: bool = True, model: object = ...) -> object:
    result = types.SimpleNamespace(hmm_fitted=hmm_fitted)
    return types.SimpleNamespace(result=result, _hmm_model=(object() if model is ... else model))


def _equal_var_cache() -> pd.DataFrame:
    return pd.DataFrame(
        {"current_ratio": [2.0] * 50 + [0.5] * 50, "regime_label": _LABELS}, index=_INDEX
    )


def _unequal_var_cache() -> pd.DataFrame:
    rng = np.random.default_rng(11)
    return pd.DataFrame(
        {
            "current_ratio": np.concatenate([rng.normal(2.0, 0.5, 50), rng.normal(0.5, 0.02, 50)]),
            "regime_label": _LABELS,
        },
        index=_INDEX,
    )


def _dte_unequal_var_cache() -> pd.DataFrame:
    rng = np.random.default_rng(12)
    return pd.DataFrame(
        {
            "debt_to_equity_abs": np.concatenate(
                [rng.normal(1.0, 0.02, 50), rng.normal(6.0, 0.5, 50)]
            ),
            "regime_label": _LABELS,
        },
        index=_INDEX,
    )


def _regime_means(cache: pd.DataFrame, metric: str) -> tuple[float, float]:
    aligned = pd.DataFrame(
        {"metric": cache[metric].dropna(), "regime": cache["regime_label"]}
    ).dropna()
    means = {str(k): float(g["metric"].mean()) for k, g in aligned.groupby("regime")}
    return min(means.values()), max(means.values())


def _ensures_hmm(args, _kwargs, result) -> bool:
    metric = args[0]
    detector = args[1]
    cache = args[2]
    # THE RULE: every prerequisite is a hard None, never a fabricated threshold
    if detector is None:
        return result is None
    inner = getattr(detector, "result", None)
    if inner is None or not getattr(inner, "hmm_fitted", False):
        return result is None
    if getattr(detector, "_hmm_model", None) is None:
        return result is None
    if metric not in cache.columns or "regime_label" not in cache.columns:
        return result is None
    if len(cache[metric].dropna()) < 30:
        return result is None
    lo, hi = _regime_means(cache, metric)
    if not isinstance(result, float):
        return False
    # the crossover sits between the two regime means
    if not (lo - 1e-9 <= result <= hi + 1e-9):
        return False
    # the direction: the bias is toward the metric's WORST end
    worst = lo if metric in {"current_ratio", "fcf_yield", "drawdown_252d"} else hi
    best = hi if worst == lo else lo
    expected_weighted = 0.6 * worst + 0.4 * best
    midpoint = (worst + best) / 2.0
    return abs(result - expected_weighted) < 1e-6 or abs(result - midpoint) < 1e-6


_HMM_CASES = (
    ("current_ratio", None, _equal_var_cache()),
    ("current_ratio", _detector(hmm_fitted=False), _equal_var_cache()),
    ("current_ratio", _detector(model=None), _equal_var_cache()),
    ("not_a_metric", _detector(), _equal_var_cache()),
    ("current_ratio", _detector(), _equal_var_cache().drop(columns=["regime_label"])),
    ("current_ratio", _detector(), _equal_var_cache().iloc[:20]),
    ("current_ratio", _detector(), _equal_var_cache()),
    ("current_ratio", _detector(), _unequal_var_cache()),
    ("debt_to_equity_abs", _detector(), _dte_unequal_var_cache()),
)

HMM_CONTRACT = Contract(
    name="_hmm_crossover_threshold",
    requires=None,
    ensures=_ensures_hmm,
    cases=_HMM_CASES,
)


def test_the_hmm_contract_holds():
    assert HMM_CONTRACT.check(_hmm_crossover_threshold) == len(_HMM_CASES)


def test_every_missing_prerequisite_returns_none():
    cache = _equal_var_cache()
    assert _hmm_crossover_threshold("current_ratio", None, cache) is None
    assert _hmm_crossover_threshold("current_ratio", _detector(hmm_fitted=False), cache) is None
    assert _hmm_crossover_threshold("current_ratio", _detector(model=None), cache) is None
    assert _hmm_crossover_threshold("not_a_metric", _detector(), cache) is None
    assert (
        _hmm_crossover_threshold("current_ratio", _detector(), cache.drop(columns=["regime_label"]))
        is None
    )
    assert _hmm_crossover_threshold("current_ratio", _detector(), cache.iloc[:20]) is None


def test_equal_variance_gives_the_exact_midpoint():
    got = _hmm_crossover_threshold("current_ratio", _detector(), _equal_var_cache())
    assert got == 1.25, got


def test_unequal_variance_gives_the_sixty_forty_weighted_midpoint():
    cache = _unequal_var_cache()
    got = _hmm_crossover_threshold("current_ratio", _detector(), cache)
    lo, hi = _regime_means(cache, "current_ratio")
    # lower-is-worse: the worst end is the LOW mean
    assert abs(got - (0.6 * lo + 0.4 * hi)) < 1e-6, (got, lo, hi)


def test_an_above_threshold_metric_is_biased_toward_the_HIGH_mean():
    """The discriminating direction rule: d/e worst is the highest mean."""
    cache = _dte_unequal_var_cache()
    got = _hmm_crossover_threshold("debt_to_equity_abs", _detector(), cache)
    lo, hi = _regime_means(cache, "debt_to_equity_abs")
    assert abs(got - (0.6 * hi + 0.4 * lo)) < 1e-6, (got, lo, hi)
    assert got > (lo + hi) / 2.0, "the bias went toward the healthy end"


def test_the_contract_refuses_a_body_that_always_sorts_ascending():
    def always_ascending(metric: str, detector, cache: pd.DataFrame) -> float | None:
        """The pre-contract shortcut: the 'worst' regime is always the lowest mean."""
        out = _hmm_crossover_threshold(metric, detector, cache)
        if out is None:
            return None
        lo, hi = _regime_means(cache, metric)
        return 0.6 * lo + 0.4 * hi

    cache = _dte_unequal_var_cache()
    try:
        HMM_CONTRACT.check(always_ascending)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the direction-blind body.
        pass
    else:
        raise AssertionError("the clause accepted a body that ignores the metric direction")
    assert not _ensures_hmm(
        ("debt_to_equity_abs", _detector(), cache),
        {},
        always_ascending("debt_to_equity_abs", _detector(), cache),
    ), "the clause accepted a crossover biased toward the wrong end"
