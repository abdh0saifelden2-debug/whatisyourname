"""R486: two-hundred-and-seventy-eighth contract -- `operator1.models.
regime_shift_predictor`: `_estimate_transition_matrix` and
`predict_regime_shifts`.

**DEFECT FOUND AND FIXED (R486): a state that never appears as a SOURCE got a
zero row, so the transition matrix was not row-stochastic.**

`_estimate_transition_matrix` filled the count matrix with zeros and then
"normalized" with `row_sums = np.maximum(row_sums, 1e-10)` -- which cannot
repair a zero row (0 / 1e-10 is still 0). Measured on
`["bull"]*35 + ["bear"]*20 + ["crash"]`: `T.sum(axis=1) == [1.0, 1.0, 0.0]`.
The newest regime by definition occurs only at the end of the series, so it is
never a source. The caller's own docstring says the matrix comes from
`monte_carlo.estimate_transition_matrix()`, which **Laplace-smooths**
(`counts = np.full((n, n), smoothing)` with `_TRANSITION_SMOOTHING = 1.0`); this
fallback did not.

Consequences measured end-to-end before the fix (current regime = the terminal
one): `prob_exit_5d = 1.0`, `prob_exit_21d = 1.0`, `expected_days_to_shift = 1.0`
and `most_probable_next_regime = ""` (empty, because the exit row summed to 0).
After the fix: `T` rows all sum to 1 (the terminal row is uniform **1/3, 1/3,
1/3**), `p_exit_5d = 0.9245`, `p_exit_21d = 0.9313`, `expected_days = 1.5`,
next regime **'bear'** at 0.5.

Measured and pinned:

* `_estimate_transition_matrix` returns `T` with **every row summing to 1**
  (the stochastic invariant) and the sorted unique labels;
* the terminal-state case: states `['bear','bull','crash']`, `T[2]` uniform;
* `predict_regime_shifts` on a frame ending in a fresh regime: current
  `crash`, `prob_exit_5d ~ 0.9245`, `prob_exit_21d ~ 0.9313`,
  `expected_days ~ 1.5`, `most_probable_next_regime == 'bear'`;
* a single-regime frame -> `(None, ['bull'])` (needs >= 2 states);
* fewer than 30 labels -> `(None, [])`;
* the guards: no `regime_label` -> error "no regime_label in cache"; fewer than
  30 labels -> "insufficient regime labels (<30 days)".

**Discriminating cases:** the row sums (pre-fix `[1,1,0]`) and the
`most_probable_next_regime` being non-empty (pre-fix `""`).

NOT pinned here: the `PredictedShift` date arithmetic and the horizon labelling.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.models.regime_shift_predictor import (
    _estimate_transition_matrix,
    predict_regime_shifts,
)

_TERMINAL = np.array(["bull"] * 35 + ["bear"] * 20 + ["crash"], dtype=object)
_TWO = np.array(["bull"] * 40 + ["bear"] * 40, dtype=object)
_ONE = np.array(["bull"] * 40, dtype=object)
_SHORT = np.array(["bull", "bear", "bull"], dtype=object)

_MATRIX_CASES = (
    (_TERMINAL,),
    (_TWO,),
    (_ONE,),
    (_SHORT,),
)

_STOCHASTIC_CONTRACT = Contract(
    name="_estimate_transition_matrix",
    requires=None,
    ensures=lambda args, _kwargs, result: _matrix_ok(result, args[0]),
    cases=_MATRIX_CASES,
)


def _matrix_ok(result, seq) -> bool:
    T, states = result
    if seq is _ONE:
        return T is None and states == ["bull"]
    if seq is _SHORT:
        return T is None and states == []
    if T is None:
        return False
    # THE INVARIANT: a row-stochastic matrix
    return (
        T.shape == (len(states), len(states))
        and bool(np.allclose(T.sum(axis=1), 1.0))
        and bool((T >= 0).all())
    )


def test_the_stochastic_contract_holds():
    assert _STOCHASTIC_CONTRACT.check(_estimate_transition_matrix) == len(_MATRIX_CASES)


def test_the_terminal_state_row_is_not_zero():
    T, states = _estimate_transition_matrix(_TERMINAL)
    assert states == ["bear", "bull", "crash"]
    assert T is not None
    assert np.allclose(T.sum(axis=1), 1.0)
    # the terminal (never-a-source) row is the Laplace-smoothed uniform row
    assert np.allclose(T[2], [1 / 3, 1 / 3, 1 / 3])


def test_the_prediction_on_a_fresh_regime():
    labels = ["bull"] * 40 + ["bear"] * 20 + ["crash"]
    idx = pd.date_range("2023-01-02", periods=len(labels), freq="B")
    cache = pd.DataFrame({"regime_label": labels}, index=idx)
    r = predict_regime_shifts(cache)
    assert r.current_regime == "crash"
    assert abs(r.prob_exit_5d - 0.9245) < 1e-3
    assert abs(r.prob_exit_21d - 0.9313) < 1e-3
    assert abs(r.expected_days_to_shift - 1.5) < 1e-3
    # the pre-fix value was empty because the exit row summed to zero
    assert r.most_probable_next_regime == "bear"
    assert abs(r.most_probable_next_prob - 0.5) < 1e-6


def test_the_prediction_guards():
    idx = pd.date_range("2023-01-02", periods=10, freq="B")
    short = pd.DataFrame({"regime_label": ["bull"] * 10}, index=idx)
    assert predict_regime_shifts(short).error == "insufficient regime labels (<30 days)"
    no_col = pd.DataFrame({"close": [1.0] * 40})
    assert predict_regime_shifts(no_col).error == "no regime_label in cache"


def test_the_single_regime_has_no_matrix():
    T, states = _estimate_transition_matrix(_ONE)
    assert T is None and states == ["bull"]


def test_the_short_series_has_no_matrix():
    T, states = _estimate_transition_matrix(_SHORT)
    assert T is None and states == []


def test_the_contract_refuses_the_zero_filled_mutation():
    """The pre-fix body: a zero count matrix leaves a zero row."""

    def zero_filled(regime_labels):
        clean = [str(r) for r in regime_labels if r is not None and str(r) != "nan"]
        if len(clean) < 30:
            return None, []
        unique = sorted(set(clean))
        n = len(unique)
        if n < 2:
            return None, unique
        idx_map = {r: i for i, r in enumerate(unique)}
        counts = np.zeros((n, n), dtype=np.float64)
        for t in range(len(clean) - 1):
            counts[idx_map[clean[t]], idx_map[clean[t + 1]]] += 1
        row_sums = np.maximum(counts.sum(axis=1, keepdims=True), 1e-10)
        return counts / row_sums, unique

    T, _states = zero_filled(_TERMINAL)
    # the pre-fix defect: the terminal row sums to zero
    assert abs(float(T.sum(axis=1)[2])) < 1e-9
    assert not bool(np.allclose(T.sum(axis=1), 1.0))
    try:
        _STOCHASTIC_CONTRACT.check(zero_filled)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the non-stochastic matrix.
        pass
    else:
        raise AssertionError("the clause accepted a matrix with a zero row")
