"""R349: hundred-and-fourteenth contract -- `estimation.select_feature_columns`, the
shared predictor-column selector for both imputers.

The docstring states the function and its parameters: "Select numeric, non-flag columns
with decent coverage for estimation features. Shared utility used by both
``missing_data_estimator`` (MAR path) and ``hidden_data_estimator`` (MNAR path) to select
predictor columns for imputation models ... ``target_vars``: Variables being estimated
(excluded from features). ``max_features``: Maximum number of feature columns to return
(default 15). ``min_coverage``: Minimum non-null fraction required (default 0.5)."

Measured and pinned:

* **the target variable is excluded** from the returned features;
* **the flag/metadata families are excluded**: `is_missing_*`, `invalid_math_*`,
  `*_source`, `*_confidence`, `*_observed`, `*_estimated`, `*_missingness_type`;
* **only the four numeric dtypes pass** (`float64`, `float32`, `int64`, `int32`) -- a
  string column and a bool flag are excluded;
* **the coverage gate**: a column with 0% coverage is excluded at the default 0.5, and
  included when `min_coverage=0.0`;
* **`max_features` caps the list** (2 -> 2) and an empty frame returns `[]`.

**The discriminating case is the flag exclusion.** A body that selected every numeric
column without the `is_missing_*` / `invalid_math_*` / `*_source` / `*_confidence`
filters still returns a list of numeric names and would feed the **flags and provenance
columns as predictors** -- the model would learn from "is this value missing", which is
the very leak the estimation path exists to avoid. The clause pins the exclusions.

NOT pinned here: the two imputers themselves (they need sklearn/LightGBM/torch).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.estimation import select_feature_columns

_INDEX = pd.date_range("2024-01-01", periods=10, freq="D")


def _frame(**columns: list) -> pd.DataFrame:
    return pd.DataFrame(columns, index=_INDEX)


_FLAGS = ("is_missing_x", "invalid_math_y", "z_source", "z_confidence")
_METADATA = ("a_observed", "b_estimated", "c_missingness_type")


def _ensures_select(args, kwargs, result) -> bool:
    df = args[0]
    target_vars = args[1] if len(args) > 1 else kwargs.get("target_vars", [])
    max_features = kwargs.get("max_features", 15)
    min_coverage = kwargs.get("min_coverage", 0.5)
    if not isinstance(result, list):
        return False
    # THE RULE: the documented exclusions
    for col in result:
        if col in target_vars:
            return False
        if col.startswith(("is_missing_", "invalid_math_")):
            return False
        if col.endswith(("_source", "_confidence", "_observed", "_estimated")):
            return False
        if col.endswith("_missingness_type"):
            return False
        if str(df[col].dtype) not in ("float64", "float32", "int64", "int32"):
            return False
        if float(df[col].notna().mean()) < min_coverage:
            return False
    # the cap holds
    if len(result) > max_features:
        return False
    # every eligible column that fits the cap is returned (no arbitrary dropping)
    eligible = [
        col
        for col in df.columns
        if col not in target_vars
        and not col.startswith(("is_missing_", "invalid_math_"))
        and not col.endswith(("_source", "_confidence", "_observed", "_estimated"))
        and not col.endswith("_missingness_type")
        and str(df[col].dtype) in ("float64", "float32", "int64", "int32")
        and float(df[col].notna().mean()) >= min_coverage
    ]
    return result == eligible[:max_features]


# the framework calls fn(*args) only (no kwargs), so each case that needs a keyword
# option is a `functools.partial` -- the clause still sees the (df, target_vars) args.
_FLAGGED_FRAME = _frame(
    target=[1.0] * 10,
    num=[1.0] * 10,
    **{name: [1.0] * 10 for name in _FLAGS},
    **{name: [1.0] * 10 for name in _METADATA},
    text=["a"] * 10,
    flag=[True] * 10,
)
_SELECT_CASES = (
    (_frame(target=[1.0] * 10, num=[1.0] * 10, sparse=[np.nan] * 10), ["target"]),
    (_FLAGGED_FRAME, ["target"]),
    (_frame(num=[1.0] * 10, num2=[2.0] * 10, num3=[3.0] * 10), []),
    (_frame(num=[1.0] * 10, sparse=[np.nan] * 10), []),
    (pd.DataFrame(index=_INDEX), []),
)

SELECT_CONTRACT = Contract(
    name="select_feature_columns", requires=None, ensures=_ensures_select, cases=_SELECT_CASES
)


def test_the_select_contract_holds():
    assert SELECT_CONTRACT.check(select_feature_columns) == len(_SELECT_CASES)


def test_the_target_variable_is_excluded():
    df = _frame(target=[1.0] * 10, num=[1.0] * 10)
    assert "target" not in select_feature_columns(df, ["target"])
    assert "num" in select_feature_columns(df, ["target"])


def test_the_flag_and_metadata_families_are_excluded():
    df = _frame(
        num=[1.0] * 10,
        **{name: [1.0] * 10 for name in _FLAGS},
        **{name: [1.0] * 10 for name in _METADATA},
    )
    got = select_feature_columns(df, [])
    assert got == ["num"], got


def test_only_the_four_numeric_dtypes_pass():
    df = _frame(num=[1.0] * 10, text=["a"] * 10, flag=[True] * 10)
    got = select_feature_columns(df, [])
    assert got == ["num"], got


def test_the_coverage_gate_and_the_cap():
    df = _frame(num=[1.0] * 10, sparse=[np.nan] * 10)
    assert select_feature_columns(df, []) == ["num"]
    assert select_feature_columns(df, [], min_coverage=0.0) == ["num", "sparse"]
    capped = _frame(num=[1.0] * 10, num2=[2.0] * 10, num3=[3.0] * 10)
    assert len(select_feature_columns(capped, [], max_features=2)) == 2
    assert select_feature_columns(pd.DataFrame(index=_INDEX), []) == []


def test_the_contract_refuses_a_body_that_selects_the_flag_columns():
    def no_flag_filter(df: pd.DataFrame, target_vars: list[str], **_kwargs) -> list[str]:
        """The pre-contract shortcut: every numeric column, flags included."""
        return [
            col
            for col in df.columns
            if col not in target_vars and str(df[col].dtype) in ("float64", "float32")
        ][:15]

    frame = _frame(num=[1.0] * 10, is_missing_x=[0.0] * 10)
    try:
        SELECT_CONTRACT.check(no_flag_filter)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the body that leaks the flags.
        pass
    else:
        raise AssertionError("the clause accepted a body that selects is_missing_* as a feature")
    assert "is_missing_x" not in select_feature_columns(frame, [])
    assert not _ensures_select((frame, []), {}, no_flag_filter(frame, [])), (
        "the clause accepted a flag column as a predictor"
    )
