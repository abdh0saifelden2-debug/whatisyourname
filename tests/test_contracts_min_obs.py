"""R433: two-hundred-and-twenty-fifth contract -- `analysis.adaptive_model_params.
compute_adaptive_min_obs`, the model-derived minimum-observation requirement.

The docstring records the R142 correction:

    the return value used to be `n_eff * multiplier` ... A threshold
    proportional to the data it judges can never be met ... The requirement is
    now a property of the MODEL only ... `required = floor * multiplier`.

The body: `multiplier = _MODEL_MULTIPLIERS.get(model_type, 3.0)`;
`floor = _MODEL_FLOORS.get(model_type, 10)`; `return max(int(floor * multiplier),
floor)`. The `cache` frame and `metric` are accepted for signature compatibility
and NEVER READ. The max guard is a safety net: on the table every `floor *
multiplier` is already an integer >= floor, so `int()` truncation never binds.

Measured and pinned (probed against the tables):

* every known model: kalman -> **30**, garch -> **100**, var -> **60**,
  lstm -> **240**, tree -> **30**, hmm -> **100**, gmm -> **45**, pelt -> **30**,
  transformer -> **400**, estimator -> **10**, baseline -> **1**;
* an unknown model -> the (3.0, 10) defaults -> **30**;
* the result is **data-independent**: kalman on a 504-row, 50-row and empty
  cache all give **30** (the R142 invariant), and the `metric` argument never
  changes it;
* the R142 note's three mismatches with `models/forecasting.py` still hold
  (garch 100 vs 60, var 60 vs 50, lstm 240 vs 100) -- recorded there, not here.

**Discriminating cases:** the per-model values (the table lookups), the unknown
default, and the data/ metric independence.

NOT pinned here: the `_MIN_OBS_*` constants in `models/forecasting.py` and the
rest of this module.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.adaptive_model_params import (
    _MODEL_FLOORS,
    _MODEL_MULTIPLIERS,
    compute_adaptive_min_obs,
)
from operator1.contracts import Contract, ContractViolation

_CACHE_504 = pd.DataFrame({"close": np.arange(504.0)}, index=pd.RangeIndex(504))
_CACHE_50 = pd.DataFrame({"close": np.arange(50.0)}, index=pd.RangeIndex(50))
_EMPTY = pd.DataFrame()


def _expected(model_type: str, cache: pd.DataFrame, metric: str = "close") -> int:
    multiplier = _MODEL_MULTIPLIERS.get(model_type, 3.0)
    floor = _MODEL_FLOORS.get(model_type, 10)
    return max(int(floor * multiplier), floor)


_CASES = (
    ("kalman", _CACHE_504),
    ("garch", _CACHE_504),
    ("var", _CACHE_504),
    ("lstm", _CACHE_504),
    ("tree", _CACHE_504),
    ("hmm", _CACHE_504),
    ("gmm", _CACHE_504),
    ("pelt", _CACHE_504),
    ("transformer", _CACHE_504),
    ("estimator", _CACHE_504),
    ("baseline", _CACHE_504),
    ("svm", _CACHE_504),
    ("kalman", _CACHE_50),
    ("kalman", _EMPTY),
    ("kalman", _CACHE_504, "open"),
)

MIN_OBS_CONTRACT = Contract(
    name="compute_adaptive_min_obs",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected(*args),
    cases=_CASES,
)


def test_the_min_obs_contract_holds():
    assert MIN_OBS_CONTRACT.check(compute_adaptive_min_obs) == len(_CASES)


def test_the_known_model_values_reproduce():
    assert compute_adaptive_min_obs("kalman", _CACHE_504) == 30
    assert compute_adaptive_min_obs("garch", _CACHE_504) == 100
    assert compute_adaptive_min_obs("var", _CACHE_504) == 60
    assert compute_adaptive_min_obs("lstm", _CACHE_504) == 240
    assert compute_adaptive_min_obs("tree", _CACHE_504) == 30
    assert compute_adaptive_min_obs("hmm", _CACHE_504) == 100
    assert compute_adaptive_min_obs("gmm", _CACHE_504) == 45
    assert compute_adaptive_min_obs("pelt", _CACHE_504) == 30
    assert compute_adaptive_min_obs("transformer", _CACHE_504) == 400
    assert compute_adaptive_min_obs("estimator", _CACHE_504) == 10
    assert compute_adaptive_min_obs("baseline", _CACHE_504) == 1


def test_an_unknown_model_uses_the_defaults():
    assert compute_adaptive_min_obs("svm", _CACHE_504) == 30


def test_the_result_is_data_and_metric_independent():
    # The R142 invariant: a threshold property of the MODEL only.
    assert compute_adaptive_min_obs("kalman", _CACHE_504) == 30
    assert compute_adaptive_min_obs("kalman", _CACHE_50) == 30
    assert compute_adaptive_min_obs("kalman", _EMPTY) == 30
    assert compute_adaptive_min_obs("kalman", _CACHE_504, "open") == 30


def test_the_contract_refuses_the_data_dependent_mutation():
    def data_dependent(model_type: str, cache: pd.DataFrame, metric: str = "close"):
        """Bad: the pre-R142 shape -- a threshold proportional to the data it judges."""
        multiplier = _MODEL_MULTIPLIERS.get(model_type, 3.0)
        floor = _MODEL_FLOORS.get(model_type, 10)
        return max(int(floor * multiplier * max(len(cache), 1)), floor)

    assert data_dependent("kalman", _CACHE_50) != compute_adaptive_min_obs("kalman", _CACHE_50)
    try:
        MIN_OBS_CONTRACT.check(data_dependent)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the pre-R142 data-dependent shape.
        pass
    else:
        raise AssertionError("the clause accepted a data-dependent minimum")


def test_the_contract_refuses_the_wrong_multiplier_mutation():
    def wrong_multiplier(model_type: str, cache: pd.DataFrame, metric: str = "close"):
        """Bad: uses a flat 2.0 multiplier for every model."""
        floor = _MODEL_FLOORS.get(model_type, 10)
        return max(int(floor * 2.0), floor)

    assert wrong_multiplier("lstm", _CACHE_504) != compute_adaptive_min_obs("lstm", _CACHE_504)
    try:
        MIN_OBS_CONTRACT.check(wrong_multiplier)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a flat multiplier.
        pass
    else:
        raise AssertionError("the clause accepted a flat multiplier")
