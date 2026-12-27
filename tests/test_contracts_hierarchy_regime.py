"""R442: two-hundred-and-thirty-fourth contract -- `analysis.hierarchy_weights.
_select_regime` and `select_regime_series`, the survival-regime selection pair
(the tier-weight regime the hierarchy lookup keys on).

`_select_regime(company_flag, country_flag, protected_flag) -> str` (spec
Section C.4), all flags coerced with `bool()`:

| company | country | protected | regime |
|---------|---------|-----------|--------|
| 0 | 0 | 0/1 | **normal** |
| 1 | 0 | 0/1 | **company_survival** |
| 0 | 1 | 0 | **modified_survival** |
| 0 | 1 | 1 | **normal** (protected by government -> standard weights) |
| 1 | 1 | 0/1 | **extreme_survival** |

`select_regime_series(df) -> pd.Series`: the vectorised twin over the three
columns `company_survival_mode_flag`, `country_survival_mode_flag`,
`country_protected_flag`; **missing columns default to a 0 series**, NaN flags
are `fillna(0).astype(int)`, the series is named `survival_regime`, and it must
agree with `_select_regime` row for row.

Measured and pinned:

* the full 3-flag truth table (8 rows) reproduces exactly, including the
  **protected country-only -> normal** row (0,1,1);
* vectorised == scalar on the same 8 combos, name `survival_regime`;
* missing columns -> all **normal**; NaN flags -> **normal** (fillna 0);
* empty frame -> empty series; bool flags (True, True, False) -> extreme_survival.

**Discriminating cases:** the protected-country-only row (the one non-obvious
branch), the company-only vs country-only split, and the vectorised/scalar
parity with missing-column defaults.

NOT pinned here: `_get_weight_vector`, `_apply_vanity_adjustment`,
`_entropy_blend_weights`, `compute_hierarchy_weights`.
"""

from __future__ import annotations

import itertools

import numpy as np
import pandas as pd

from operator1.analysis.hierarchy_weights import _select_regime, select_regime_series
from operator1.contracts import Contract, ContractViolation


def _expected_regime(company_flag, country_flag, protected_flag) -> str:
    company = bool(company_flag)
    country = bool(country_flag)
    protected = bool(protected_flag)
    if not company and not country:
        return "normal"
    if company and not country:
        return "company_survival"
    if not company and country:
        return "normal" if protected else "modified_survival"
    return "extreme_survival"


_COMBOS = list(itertools.product((0, 1), repeat=3))
_FLAG_DF = pd.DataFrame(
    {
        "company_survival_mode_flag": [c[0] for c in _COMBOS],
        "country_survival_mode_flag": [c[1] for c in _COMBOS],
        "country_protected_flag": [c[2] for c in _COMBOS],
    }
)
_MISSING_DF = pd.DataFrame({"x": [1, 2, 3]})
_NAN_DF = pd.DataFrame(
    {
        "company_survival_mode_flag": [np.nan],
        "country_survival_mode_flag": [np.nan],
        "country_protected_flag": [np.nan],
    }
)
_BOOL_DF = pd.DataFrame(
    {
        "company_survival_mode_flag": [True],
        "country_survival_mode_flag": [True],
        "country_protected_flag": [False],
    }
)
_EMPTY_DF = pd.DataFrame()
# One NaN column: the real body fills it to 0 (-> company_survival); a body
# without fillna(0) keeps NaN comparisons false and falls back to "normal".
_NAN_ONE_DF = pd.DataFrame(
    {
        "company_survival_mode_flag": [1.0],
        "country_survival_mode_flag": [np.nan],
        "country_protected_flag": [0.0],
    }
)


def _expected_series(df: pd.DataFrame) -> list[str]:
    n = len(df.index)
    company = (
        df.get("company_survival_mode_flag", pd.Series(0, index=df.index)).fillna(0).astype(int)
    )
    country = (
        df.get("country_survival_mode_flag", pd.Series(0, index=df.index)).fillna(0).astype(int)
    )
    protected = df.get("country_protected_flag", pd.Series(0, index=df.index)).fillna(0).astype(int)
    regimes = pd.Series("normal", index=df.index, dtype="object")
    regimes = regimes.where(~((company == 1) & (country == 0)), other="company_survival")
    regimes = regimes.where(
        ~((company == 0) & (country == 1) & (protected == 0)),
        other="modified_survival",
    )
    regimes = regimes.where(~((company == 1) & (country == 1)), other="extreme_survival")
    return list(regimes) if n else []


_REGIME_CASES = _COMBOS
_SERIES_CASES = (_FLAG_DF, _MISSING_DF, _NAN_DF, _NAN_ONE_DF, _BOOL_DF, _EMPTY_DF)

REGIME_CONTRACT = Contract(
    name="_select_regime",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected_regime(*args),
    cases=_REGIME_CASES,
)
SERIES_CONTRACT = Contract(
    name="select_regime_series",
    requires=None,
    ensures=lambda args, _kwargs, result: list(result) == _expected_series(*args),
    cases=_SERIES_CASES,
)


def test_the_regime_contract_holds():
    assert REGIME_CONTRACT.check(_select_regime) == len(_REGIME_CASES)


def test_the_full_truth_table_reproduces():
    expected = {
        (0, 0, 0): "normal",
        (0, 0, 1): "normal",
        (0, 1, 0): "modified_survival",
        (0, 1, 1): "normal",
        (1, 0, 0): "company_survival",
        (1, 0, 1): "company_survival",
        (1, 1, 0): "extreme_survival",
        (1, 1, 1): "extreme_survival",
    }
    for combo, label in expected.items():
        assert _select_regime(*combo) == label, combo


def test_the_protected_country_only_row_is_normal():
    # The one non-obvious branch: country crisis but government-protected -> normal.
    assert _select_regime(0, 1, 1) == "normal"
    assert _select_regime(0, 1, 0) == "modified_survival"


def test_the_series_contract_holds():
    assert SERIES_CONTRACT.check(select_regime_series) == len(_SERIES_CASES)


def test_the_vectorised_series_matches_the_scalar():
    got = select_regime_series(_FLAG_DF)
    assert list(got) == [_select_regime(*c) for c in _COMBOS]
    assert got.name == "survival_regime"


def test_the_missing_and_nan_columns_default_to_normal():
    assert list(select_regime_series(_MISSING_DF)) == ["normal"] * 3
    assert list(select_regime_series(_NAN_DF)) == ["normal"]
    assert list(select_regime_series(_EMPTY_DF)) == []


def test_bool_flags_are_coerced():
    assert list(select_regime_series(_BOOL_DF)) == ["extreme_survival"]


def test_the_contract_refuses_the_protected_branch_mutation():
    def wrong_protected(company_flag, country_flag, protected_flag):
        """Bad: treats the protected country-only case as modified_survival."""
        company = bool(company_flag)
        country = bool(country_flag)
        if not company and not country:
            return "normal"
        if company and not country:
            return "company_survival"
        if not company and country:
            return "modified_survival"
        return "extreme_survival"

    assert wrong_protected(0, 1, 1) != _select_regime(0, 1, 1)
    try:
        REGIME_CONTRACT.check(wrong_protected)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the wrong protected-country branch.
        pass
    else:
        raise AssertionError("the clause accepted a wrong protected-country branch")


def test_the_contract_refuses_the_no_fillna_mutation():
    def no_fillna(df: pd.DataFrame):
        """Bad: drops the fillna(0) so NaN flags poison the comparisons."""
        company = df.get("company_survival_mode_flag", pd.Series(0, index=df.index)).astype(float)
        country = df.get("country_survival_mode_flag", pd.Series(0, index=df.index)).astype(float)
        protected = df.get("country_protected_flag", pd.Series(0, index=df.index)).astype(float)
        regimes = pd.Series("normal", index=df.index, dtype="object")
        regimes = regimes.where(~((company == 1) & (country == 0)), other="company_survival")
        regimes = regimes.where(
            ~((company == 0) & (country == 1) & (protected == 0)),
            other="modified_survival",
        )
        regimes = regimes.where(~((company == 1) & (country == 1)), other="extreme_survival")
        return regimes

    # On NaN flags the real body returns "normal" (fillna 0); the mutant keeps NaN
    # comparisons false -> also normal, so the discriminating frame is a NaN-in-one-
    # column row where the comparison differs.
    df = pd.DataFrame(
        {
            "company_survival_mode_flag": [1.0],
            "country_survival_mode_flag": [np.nan],
            "country_protected_flag": [0.0],
        }
    )
    real = list(select_regime_series(df))
    got = list(no_fillna(df))
    assert real == ["company_survival"], real
    assert got != real
    try:
        SERIES_CONTRACT.check(no_fillna)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body without the fillna(0) coercion.
        pass
    else:
        raise AssertionError("the clause accepted a body without fillna(0)")
