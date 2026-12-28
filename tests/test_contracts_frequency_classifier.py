"""R479: two-hundred-and-seventy-first contract -- `operator1.models.
_frequency_classifier`: `classify_column_frequency`, `detect_filing_change_days`,
`get_quarterly_change_variance`, `add_filing_timing_features`,
`get_filing_change_derivative`.

**DOCSTRING CORRECTED (R479):** `get_filing_change_derivative` claimed "the
derivative is the **absolute** change on filing days", but the body is
`cache[var].diff().fillna(0)` -- a **signed** change. The signed value is the
intended one (its only caller, `models/forecasting.py:3744`, gates on
`.abs().sum() > 0` and feeds Tree/VAR models, where the revision direction is
information), so the docstring was fixed, not the code. Docstring and body came
from the same original commit (03ed590).

Contracts:

* `classify_column_frequency(series)`: no non-NaN values -> **constant**; at most
  1 unique -> **constant**; else `unique_ratio = n_unique / n_valid` decides --
  `> 0.10` daily, `> 0.01` quarterly, `> 0.002` annual, else **constant**.
* `detect_filing_change_days(series)`: `diff().abs() > 0`, plus the **first
  valid index is always True** (the first filing counts as an arrival).
* `get_quarterly_change_variance(series)`: variance of the non-zero diffs;
  **0.0 when fewer than 2 non-zero diffs**.
* `add_filing_timing_features(cache, var)`: adds `{var}_days_since_filing`
  (0 at each filing, counting up between) and `{var}_filing_arrived` (1.0 on a
  filing day); returns only the columns it actually added.
* `get_filing_change_derivative(cache, var)`: `{var}_filing_change` =
  `diff().fillna(0)` -- **signed**, 0.0 on the first row; returns the column
  name and does not recompute if the column exists.

Measured and pinned:

* classification: a 252-row random walk -> **daily**; 4 blocks of 63 rows ->
  **quarterly**; a constant 252-row series and an all-NaN and an empty series ->
  **constant**;
* change days on the quarterly series: **4** True (one per filing, including the
  first); variance on that series **0.0** (its non-zero diffs are all 1.0);
  variance on a 2-row series **0.0**;
* timing features on the quarterly frame: exactly the two columns, with
  `days_since_filing` [0.0, 1.0, 2.0, ...] and `arrived` [1.0, 0.0, 0.0, ...];
* the derivative on [10, 10, 12, 9, 9] -> **[0.0, 0.0, 2.0, -3.0, 0.0]** (the
  -3.0 is the signed change; an absolute body would give 3.0).

**Discriminating cases:** the four `unique_ratio` thresholds, the first-index
only-True rule, and the **signed** derivative (-3.0, not 3.0).

NOT pinned here: the `segment_cumsum` import from `derived_variables`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.models._frequency_classifier import (
    add_filing_timing_features,
    classify_column_frequency,
    detect_filing_change_days,
    get_filing_change_derivative,
    get_quarterly_change_variance,
)

_DAILY = pd.Series(np.random.default_rng(1).normal(size=252))
_QUARTERLY = pd.Series([10.0] * 63 + [11.0] * 63 + [12.0] * 63 + [13.0] * 63)
_ANNUAL_CONST = pd.Series([5.0] * 252)
_ALLNAN = pd.Series([np.nan] * 10)
_EMPTY = pd.Series(dtype=float)
# unique_ratio exactly 0.2: > 0.10 -> daily. A body with the threshold at 0.50
# would call this quarterly, so it discriminates the 0.10 rule.
_BAND = pd.Series(list(range(20)) + [0] * 80)
_SHORT = pd.Series([1.0, 2.0])
_DERIV_FRAME = pd.DataFrame({"x": pd.Series([10.0, 10.0, 12.0, 9.0, 9.0])})

_CLASSIFY_CONTRACT = Contract(
    name="classify_column_frequency",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _CLASSIFY[id(args[0])],
    cases=(
        (_DAILY,),
        (_QUARTERLY,),
        (_ANNUAL_CONST,),
        (_ALLNAN,),
        (_EMPTY,),
        (_BAND,),
    ),
)
_CLASSIFY = {
    id(_DAILY): "daily",
    id(_QUARTERLY): "quarterly",
    id(_ANNUAL_CONST): "constant",
    id(_ALLNAN): "constant",
    id(_EMPTY): "constant",
    id(_BAND): "daily",
}

_CHANGE_CONTRACT = Contract(
    name="detect_filing_change_days",
    requires=None,
    ensures=lambda args, _kwargs, result: int(result.sum()) == 4 and bool(result.iloc[0]),
    cases=((_QUARTERLY,),),
)

_VAR_CONTRACT = Contract(
    name="get_quarterly_change_variance",
    requires=None,
    ensures=lambda _args, _kwargs, result: result == 0.0,
    cases=((_QUARTERLY,), (_ANNUAL_CONST,), (_SHORT,)),
)


def _timing_ok(result, _kwargs) -> bool:
    cols = result
    return cols == ["x_days_since_filing", "x_filing_arrived"]


_TIMING_CONTRACT = Contract(
    name="add_filing_timing_features",
    requires=None,
    ensures=lambda _args, _kwargs, result: _timing_ok(result, _kwargs),
    cases=((pd.DataFrame({"x": _QUARTERLY}), "x"),),
)

_DERIV_CONTRACT = Contract(
    name="get_filing_change_derivative",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        result == "x_filing_change"
        and args[0]["x_filing_change"].tolist() == [0.0, 0.0, 2.0, -3.0, 0.0]
    ),
    cases=((pd.DataFrame({"x": pd.Series([10.0, 10.0, 12.0, 9.0, 9.0])}), "x"),),
)


def test_the_classify_contract_holds():
    assert _CLASSIFY_CONTRACT.check(classify_column_frequency) == 6


def test_the_classification_thresholds():
    assert classify_column_frequency(_DAILY) == "daily"
    assert classify_column_frequency(_QUARTERLY) == "quarterly"
    assert classify_column_frequency(_ANNUAL_CONST) == "constant"
    assert classify_column_frequency(_ALLNAN) == "constant"
    assert classify_column_frequency(_EMPTY) == "constant"
    assert classify_column_frequency(_BAND) == "daily"


def test_the_change_contract_holds():
    assert _CHANGE_CONTRACT.check(detect_filing_change_days) == 1


def test_the_change_days_and_first_index():
    mask = detect_filing_change_days(_QUARTERLY)
    assert int(mask.sum()) == 4
    assert bool(mask.iloc[0]) is True  # the first filing counts
    assert mask.iloc[63] and mask.iloc[126] and mask.iloc[189]


def test_the_variance_contract_holds():
    assert _VAR_CONTRACT.check(get_quarterly_change_variance) == 3


def test_the_quarterly_variance_is_zero_for_unit_steps():
    # the non-zero diffs are all 1.0, so their variance is 0.0
    assert get_quarterly_change_variance(_QUARTERLY) == 0.0
    assert get_quarterly_change_variance(_ANNUAL_CONST) == 0.0
    assert get_quarterly_change_variance(_SHORT) == 0.0


def test_the_timing_features_contract_holds():
    assert _TIMING_CONTRACT.check(add_filing_timing_features) == 1


def test_the_timing_columns_and_values():
    cache = pd.DataFrame({"x": _QUARTERLY})
    cols = add_filing_timing_features(cache, "x")
    assert cols == ["x_days_since_filing", "x_filing_arrived"]
    assert cache["x_days_since_filing"].iloc[:3].tolist() == [0.0, 1.0, 2.0]
    assert cache["x_filing_arrived"].iloc[:3].tolist() == [1.0, 0.0, 0.0]


def test_the_derivative_contract_holds():
    assert _DERIV_CONTRACT.check(get_filing_change_derivative) == 1


def test_the_derivative_is_signed_not_absolute():
    frame = pd.DataFrame({"x": pd.Series([10.0, 10.0, 12.0, 9.0, 9.0])})
    col = get_filing_change_derivative(frame, "x")
    assert col == "x_filing_change"
    assert frame["x_filing_change"].tolist() == [0.0, 0.0, 2.0, -3.0, 0.0]
    # an ABSOLUTE body (what the old docstring claimed) would give 3.0, not -3.0
    assert frame["x_filing_change"].iloc[3] == -3.0


def test_the_contract_refuses_the_absolute_derivative_mutation():
    def absolute_derivative(cache: pd.DataFrame, var: str) -> str:
        """Bad: the old docstring's claim -- writes the ABSOLUTE change."""
        col_name = f"{var}_filing_change"
        cache[col_name] = cache[var].diff().abs().fillna(0)
        return col_name

    frame = pd.DataFrame({"x": pd.Series([10.0, 10.0, 12.0, 9.0, 9.0])})
    absolute_derivative(frame, "x")
    assert frame["x_filing_change"].iloc[3] == 3.0
    try:
        _DERIV_CONTRACT.check(absolute_derivative)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the absolute change.
        pass
    else:
        raise AssertionError("the clause accepted the absolute change")


def test_the_contract_refuses_the_no_first_index_mutation():
    def no_first_index(series: pd.Series) -> pd.Series:
        """Bad: drops the first-valid-index = True rule."""
        return series.diff().abs() > 0

    got = no_first_index(_QUARTERLY)
    assert int(got.sum()) == 3  # the first filing is missed
    assert not bool(got.iloc[0])
    try:
        _CHANGE_CONTRACT.check(no_first_index)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the missed first filing.
        pass
    else:
        raise AssertionError("the clause accepted the missed first filing")
