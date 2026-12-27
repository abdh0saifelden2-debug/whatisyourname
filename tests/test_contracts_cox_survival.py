"""R457: two-hundred-and-forty-eighth-plus-one contract (R457) --
`analysis.survival_mode.compute_cox_survival_score`, the Cox Proportional
Hazards survival score with its fallback ladder.

The body returns an all-NaN series named `cox_survival_score` (the documented
fallback) in five situations:

1. **lifelines not installed** -> NaN;
2. **fewer than 2 covariates** present among current_ratio,
   debt_to_equity_abs, fcf_yield, drawdown_252d -> NaN;
3. **no `company_survival_mode_flag` column** -> NaN;
4. **fewer than 5 events or fewer than 50 complete rows** -> NaN;
5. a fit exception -> NaN.

Otherwise it fits `CoxPHFitter(penalizer=0.1)` with duration = a run-length
counter that resets to 1.0 at each event (the event column is
`company_survival_mode_flag`), predicts the partial hazard on
`ffill_bfill_frame(df[covariates])`, and returns
`1 / (1 + exp(-log(hazard.clip(1e-10))))`, named `cox_survival_score`.

Measured and pinned:

* a 1-covariate frame -> all NaN (len preserved), name cox_survival_score;
* 2 covariates but no flag column -> all NaN;
* 20 rows with the flag -> all NaN (<50 rows);
* 60 rows with 3 events -> all NaN (<5 events);
* 60 rows, 4 covariates, 10 events -> the fit succeeds: **head [0.97431,
  0.971038, 0.967364]**, min/max [0.02569, 0.97431], not NaN, named
  cox_survival_score.

**Discriminating cases:** the four NaN fallbacks (a body that returned a
sigmoid score instead of NaN would differ), and the seeded fit head values.

NOT pinned here: `compute_discrete_time_survival` and the rest of the module.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.survival_mode import compute_cox_survival_score
from operator1.contracts import Contract, ContractViolation

_IDX5 = pd.RangeIndex(5)
_FEW_COVARS = pd.DataFrame({"current_ratio": [1.0] * 5}, index=_IDX5)
_NO_FLAG = pd.DataFrame({"current_ratio": [1.0] * 5, "fcf_yield": [0.1] * 5}, index=_IDX5)
_SHORT = pd.DataFrame(
    {
        "current_ratio": [1.0] * 20,
        "fcf_yield": [0.1] * 20,
        "company_survival_mode_flag": [1] * 20,
    },
    index=pd.RangeIndex(20),
)
_FEW_EVENTS = pd.DataFrame(
    {
        "current_ratio": np.linspace(0.5, 3, 60),
        "fcf_yield": np.linspace(0, 0.1, 60),
        "company_survival_mode_flag": [1] * 3 + [0] * 57,
    },
    index=pd.RangeIndex(60),
)
_FIT = pd.DataFrame(
    {
        "current_ratio": np.linspace(0.5, 3, 60),
        "debt_to_equity_abs": np.linspace(0.5, 4, 60),
        "fcf_yield": np.linspace(-0.05, 0.1, 60),
        "drawdown_252d": np.linspace(-0.5, 0, 60),
        "company_survival_mode_flag": [1] * 10 + [0] * 50,
    },
    index=pd.RangeIndex(60),
)

_CASES = (_FEW_COVARS, _NO_FLAG, _SHORT, _FEW_EVENTS, _FIT)


def _matches(result: pd.Series, df: pd.DataFrame) -> bool:
    if result.name != "cox_survival_score":
        return False
    if len(result) != len(df):
        return False
    if df is _FIT:
        if result.isna().any():
            return False
        head = [0.97431, 0.971038, 0.967364]
        if not all(abs(float(a) - b) < 1e-5 for a, b in zip(list(result)[:3], head, strict=False)):
            return False
        if abs(float(result.min()) - 0.02569) > 1e-4:
            return False
        return abs(float(result.max()) - 0.97431) < 1e-4
    return bool(result.isna().all())


COX_CONTRACT = Contract(
    name="compute_cox_survival_score",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(result, args[0]),
    cases=_CASES,
)


def test_the_cox_contract_holds():
    assert COX_CONTRACT.check(compute_cox_survival_score) == len(_CASES)


def test_the_four_fallbacks_are_all_nan():
    for df in (_FEW_COVARS, _NO_FLAG, _SHORT, _FEW_EVENTS):
        r = compute_cox_survival_score(df)
        assert r.isna().all(), len(df)
        assert r.name == "cox_survival_score", len(df)
        assert len(r) == len(df), len(df)


def test_the_fit_path_reproduces():
    r = compute_cox_survival_score(_FIT)
    assert not r.isna().any()
    assert [round(float(x), 6) for x in r.values[:3]] == [0.97431, 0.971038, 0.967364]
    assert round(float(r.min()), 5) == 0.02569
    assert round(float(r.max()), 5) == 0.97431


def test_the_contract_refuses_the_sigmoid_fallback_mutation():
    def sigmoid_fallback(df: pd.DataFrame):
        """Bad: returns 0.5 for every row instead of the all-NaN fallback."""
        return pd.Series(0.5, index=df.index, name="cox_survival_score")

    got = sigmoid_fallback(_FEW_COVARS)
    assert not got.isna().all()
    try:
        COX_CONTRACT.check(sigmoid_fallback)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a non-NaN fallback.
        pass
    else:
        raise AssertionError("the clause accepted a non-NaN fallback")


def test_the_contract_refuses_the_wrong_name_mutation():
    def wrong_name(df: pd.DataFrame):
        """Bad: names the series 'survival_score'."""
        r = compute_cox_survival_score(df)
        return r.rename("survival_score")

    got = wrong_name(_FEW_COVARS)
    assert got.name != "cox_survival_score"
    try:
        COX_CONTRACT.check(wrong_name)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a wrong series name.
        pass
    else:
        raise AssertionError("the clause accepted a wrong series name")
