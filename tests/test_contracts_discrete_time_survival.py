"""R458: two-hundred-and-fiftieth contract -- `analysis.survival_mode.
compute_discrete_time_survival`, the discrete-time (quarterly/annual) survival
score.

The body returns an all-NaN series named `discrete_survival_score` when:

1. **fewer than 2 covariates** present among current_ratio,
   debt_to_equity_abs, fcf_yield;
2. **no `company_survival_mode_flag` column**;
3. **fewer than 2 events or fewer than 4 complete rows**;
4. a fit exception.

Otherwise it fits a `LogisticRegression(penalty="l2", C=1.0, max_iter=200,
class_weight="balanced")` on the standardised covariates, predicts the distress
probability for **all rows** of the original frame (`df[covariates].ffill()
.fillna(0)`), and returns the probability series named
`discrete_survival_score`.

Measured and pinned:

* a 1-covariate frame -> all NaN (name and length preserved);
* 2 covariates but no flag column -> all NaN;
* 3 rows with the flag -> all NaN (<4 rows);
* 5 rows with 1 event -> all NaN (<2 events);
* a 30-row frame (6 events, current_ratio + fcf_yield) -> the fit succeeds:
  **head [0.941277, 0.918763, 0.888638]**, min/max [0.000649, 0.941277],
  not NaN, named discrete_survival_score.

**Discriminating cases:** the four NaN fallbacks and the seeded logistic fit
head values.

NOT pinned here: the country/protected flag helpers and the rest of the module.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.survival_mode import compute_discrete_time_survival
from operator1.contracts import Contract, ContractViolation

_FEW_COVARS = pd.DataFrame({"current_ratio": [1.0] * 5}, index=pd.RangeIndex(5))
_NO_FLAG = pd.DataFrame(
    {"current_ratio": [1.0] * 5, "fcf_yield": [0.1] * 5}, index=pd.RangeIndex(5)
)
_SHORT = pd.DataFrame(
    {
        "current_ratio": [1.0] * 3,
        "fcf_yield": [0.1] * 3,
        "company_survival_mode_flag": [1] * 3,
    },
    index=pd.RangeIndex(3),
)
_ONE_EVENT = pd.DataFrame(
    {
        "current_ratio": [1.0, 2.0, 1.0, 2.0, 1.0],
        "fcf_yield": [0.1, 0.2, 0.1, 0.2, 0.1],
        "company_survival_mode_flag": [1, 0, 0, 0, 0],
    },
    index=pd.RangeIndex(5),
)
_N = 30
_FIT = pd.DataFrame(
    {
        "current_ratio": np.linspace(0.5, 3, _N),
        "fcf_yield": np.linspace(-0.05, 0.1, _N),
        "company_survival_mode_flag": [1] * 6 + [0] * (_N - 6),
    },
    index=pd.RangeIndex(_N),
)

_CASES = (_FEW_COVARS, _NO_FLAG, _SHORT, _ONE_EVENT, _FIT)


def _matches(result: pd.Series, df: pd.DataFrame) -> bool:
    if result.name != "discrete_survival_score":
        return False
    if len(result) != len(df):
        return False
    if df is _FIT:
        if result.isna().any():
            return False
        head = [0.941277, 0.918763, 0.888638]
        if not all(abs(float(a) - b) < 1e-5 for a, b in zip(list(result)[:3], head, strict=False)):
            return False
        return abs(float(result.min()) - 0.000649) < 1e-4
    return bool(result.isna().all())


DISCRETE_CONTRACT = Contract(
    name="compute_discrete_time_survival",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(result, args[0]),
    cases=_CASES,
)


def test_the_discrete_contract_holds():
    assert DISCRETE_CONTRACT.check(compute_discrete_time_survival) == len(_CASES)


def test_the_four_fallbacks_are_all_nan():
    for df in (_FEW_COVARS, _NO_FLAG, _SHORT, _ONE_EVENT):
        r = compute_discrete_time_survival(df)
        assert r.isna().all(), len(df)
        assert r.name == "discrete_survival_score", len(df)
        assert len(r) == len(df), len(df)


def test_the_fit_path_reproduces():
    r = compute_discrete_time_survival(_FIT)
    assert not r.isna().any()
    assert [round(float(x), 6) for x in r.values[:3]] == [0.941277, 0.918763, 0.888638]
    assert round(float(r.min()), 6) == 0.000649
    assert round(float(r.max()), 6) == 0.941277


def test_the_contract_refuses_the_wrong_name_mutation():
    def wrong_name(df: pd.DataFrame, freq: str = "Q"):
        """Bad: names the series 'survival_score'."""
        return compute_discrete_time_survival(df, freq).rename("survival_score")

    got = wrong_name(_FEW_COVARS)
    assert got.name != "discrete_survival_score"
    try:
        DISCRETE_CONTRACT.check(wrong_name)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a wrong series name.
        pass
    else:
        raise AssertionError("the clause accepted a wrong series name")


def test_the_contract_refuses_the_sigmoid_fallback_mutation():
    def sigmoid_fallback(df: pd.DataFrame, freq: str = "Q"):
        """Bad: returns 0.5 everywhere instead of the all-NaN fallback."""
        return pd.Series(0.5, index=df.index, name="discrete_survival_score")

    got = sigmoid_fallback(_FEW_COVARS)
    assert not got.isna().all()
    try:
        DISCRETE_CONTRACT.check(sigmoid_fallback)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a non-NaN fallback.
        pass
    else:
        raise AssertionError("the clause accepted a non-NaN fallback")
