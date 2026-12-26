"""R348: hundred-and-thirteenth contract -- `hidden_data_estimator`'s sensitivity bounds
and the variable-direction heuristic that picks which side the MNAR shift goes.

The docstring states the function's job: "Compute pessimistic/optimistic bounds and
tipping points. Returns (lower_bound, upper_bound, tipping_point)." The body states the
rule at its branch: "Pessimism factor: hidden values are likely worse ... Determine
'unfavorable' direction from variable semantics" -- with `unfavorable_low =
_is_higher_better(var)`.

Measured and pinned:

* **`_is_higher_better`** returns **False for the nine lower-is-better names**
  (`total_liabilities`, `current_liabilities`, `short_term_debt`, `long_term_debt`,
  `total_debt_asof`, `net_debt`, `debt_to_equity`, `net_debt_to_ebitda`,
  `interest_expense`) and **True for everything else**, including an unknown name -- the
  docstring says the two sets are disjoint and only the lower set is consulted;
* **higher-is-better bounds** (e.g. `revenue`): `lower = p5 - 0.5*std` and `upper = p75`
  (measured 0.13 and 77.5 on a 10..100 series);
* **lower-is-better bounds** (e.g. `total_debt_asof`): `lower = p25` and
  `upper = p95 + 0.5*std` (measured 32.5 and 109.87);
* **the tipping point flips with the direction**: `mean - 1.5*std` for higher-is-better
  (11.88) and **`mean + 1.5*std`** for lower-is-better (98.12);
* **three guards return all-NaN**: no MNAR row, fewer than 5 observed values, or a
  variable not in the frame.

**The discriminating case is the direction flip.** A body that used the same
`mean - 1.5*std` tipping point for both directions still returns a float series of the
right shape and would place a **debt variable's tipping point below its own mean** --
i.e. it would call the healthy side "concerning". The clause pins the flip.

NOT pinned here: the Heckman two-stage model, the pattern mixture and the GAIN imputer
(they need statsmodels/torch and a real frame).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.estimation.hidden_data_estimator import (
    _compute_sensitivity_bounds,
    _is_higher_better,
)

_LOWER_IS_BETTER = {
    "total_liabilities",
    "current_liabilities",
    "short_term_debt",
    "long_term_debt",
    "total_debt_asof",
    "net_debt",
    "debt_to_equity",
    "net_debt_to_ebitda",
    "interest_expense",
}
_INDEX = pd.date_range("2024-01-01", periods=20, freq="D")
_OBSERVED = list(np.linspace(10.0, 100.0, 15))
_MASK = pd.Series([False] * 15 + [True] * 5, index=_INDEX)
_NO_MASK = pd.Series([False] * 20, index=_INDEX)


def _frame(var: str, values: list[float]) -> pd.DataFrame:
    return pd.DataFrame({var: values}, index=_INDEX)


def _ensures_direction(args, _kwargs, result) -> bool:
    var = args[0]
    if not isinstance(result, bool):
        return False
    # THE RULE: only the lower-is-better set is consulted; everything else is higher
    return result == (var not in _LOWER_IS_BETTER)


def _ensures_bounds(args, _kwargs, result) -> bool:
    df, var, mnar_mask = args[0], args[1], args[2]
    if not isinstance(result, tuple) or len(result) != 3:
        return False
    lower, upper, tipping = result
    if not all(isinstance(s, pd.Series) for s in (lower, upper, tipping)):
        return False
    if not mnar_mask.any() or var not in df.columns:
        return bool(lower.isna().all() and upper.isna().all() and tipping.isna().all())
    observed = df[var].dropna()
    if len(observed) < 5:
        return bool(lower.isna().all() and upper.isna().all() and tipping.isna().all())
    std = float(observed.std())
    mean = float(observed.mean())
    # THE RULE: the direction flips BOTH the bounds and the tipping point
    if _is_higher_better(var):
        expected_lower = float(observed.quantile(0.05)) - 0.5 * std
        expected_upper = float(observed.quantile(0.75))
        expected_tip = mean - 1.5 * std
    else:
        expected_lower = float(observed.quantile(0.25))
        expected_upper = float(observed.quantile(0.95)) + 0.5 * std
        expected_tip = mean + 1.5 * std
    row = mnar_mask[mnar_mask].index[0]
    return (
        abs(float(lower[row]) - expected_lower) < 1e-9
        and abs(float(upper[row]) - expected_upper) < 1e-9
        and abs(float(tipping[row]) - expected_tip) < 1e-9
    )


_HIGHER_IS_BETTER = ("revenue", "current_ratio", "cash_and_equivalents", "unknown_xyz")
_DIRECTION_CASES = [
    *((name,) for name in sorted(_LOWER_IS_BETTER)),
    *((name,) for name in _HIGHER_IS_BETTER),
]
_BOUNDS_CASES = (
    (_frame("revenue", _OBSERVED + [np.nan] * 5), "revenue", _MASK),
    (_frame("total_debt_asof", _OBSERVED + [np.nan] * 5), "total_debt_asof", _MASK),
    (_frame("revenue", _OBSERVED + [np.nan] * 5), "revenue", _NO_MASK),
    (_frame("revenue", [1.0, 2.0, 3.0] + [np.nan] * 17), "revenue", _MASK),
    (_frame("revenue", _OBSERVED + [np.nan] * 5), "nope", _MASK),
)

DIRECTION_CONTRACT = Contract(
    name="_is_higher_better", requires=None, ensures=_ensures_direction, cases=_DIRECTION_CASES
)
BOUNDS_CONTRACT = Contract(
    name="_compute_sensitivity_bounds", requires=None, ensures=_ensures_bounds, cases=_BOUNDS_CASES
)


def test_the_two_contracts_hold():
    assert DIRECTION_CONTRACT.check(_is_higher_better) == len(_DIRECTION_CASES)
    assert BOUNDS_CONTRACT.check(_compute_sensitivity_bounds) == len(_BOUNDS_CASES)


def test_only_the_lower_is_better_names_are_lower_is_better():
    for name in _LOWER_IS_BETTER:
        assert _is_higher_better(name) is False, name
    for name in ("revenue", "current_ratio", "cash_and_equivalents", "unknown_xyz"):
        assert _is_higher_better(name) is True, name


def test_the_bounds_use_the_documented_formulas():
    higher = _compute_sensitivity_bounds(
        _frame("revenue", _OBSERVED + [np.nan] * 5), "revenue", _MASK
    )
    observed = pd.Series(_OBSERVED)
    std = float(observed.std())
    row = _MASK[_MASK].index[0]
    assert abs(float(higher[0][row]) - (float(observed.quantile(0.05)) - 0.5 * std)) < 1e-9
    assert abs(float(higher[1][row]) - float(observed.quantile(0.75))) < 1e-9
    lower = _compute_sensitivity_bounds(
        _frame("total_debt_asof", _OBSERVED + [np.nan] * 5), "total_debt_asof", _MASK
    )
    assert abs(float(lower[0][row]) - float(observed.quantile(0.25))) < 1e-9
    assert abs(float(lower[1][row]) - (float(observed.quantile(0.95)) + 0.5 * std)) < 1e-9


def test_the_tipping_point_flips_with_the_variable_direction():
    """The discriminating rule: `mean - 1.5*std` for higher, `mean + 1.5*std` for lower."""
    observed = pd.Series(_OBSERVED)
    std = float(observed.std())
    mean = float(observed.mean())
    row = _MASK[_MASK].index[0]
    higher = _compute_sensitivity_bounds(
        _frame("revenue", _OBSERVED + [np.nan] * 5), "revenue", _MASK
    )
    assert abs(float(higher[2][row]) - (mean - 1.5 * std)) < 1e-9
    lower = _compute_sensitivity_bounds(
        _frame("total_debt_asof", _OBSERVED + [np.nan] * 5), "total_debt_asof", _MASK
    )
    assert abs(float(lower[2][row]) - (mean + 1.5 * std)) < 1e-9
    assert float(lower[2][row]) > mean > float(higher[2][row])


def test_the_three_guards_return_all_nan():
    for df, var, mask in (
        (_frame("revenue", _OBSERVED + [np.nan] * 5), "revenue", _NO_MASK),
        (_frame("revenue", [1.0, 2.0, 3.0] + [np.nan] * 17), "revenue", _MASK),
        (_frame("revenue", _OBSERVED + [np.nan] * 5), "nope", _MASK),
    ):
        lower, upper, tipping = _compute_sensitivity_bounds(df, var, mask)
        assert lower.isna().all() and upper.isna().all() and tipping.isna().all()


def test_the_contract_refuses_a_body_that_uses_one_tipping_direction():
    def one_direction(df: pd.DataFrame, var: str, mnar_mask: pd.Series):
        """The pre-contract shortcut: `mean - 1.5*std` for BOTH directions."""
        lower = pd.Series(np.nan, index=df.index, dtype=float)
        upper = pd.Series(np.nan, index=df.index, dtype=float)
        tipping = pd.Series(np.nan, index=df.index, dtype=float)
        if not mnar_mask.any() or var not in df.columns:
            return lower, upper, tipping
        observed = df[var].dropna()
        if len(observed) < 5:
            return lower, upper, tipping
        std = float(observed.std())
        lower.loc[mnar_mask] = float(observed.quantile(0.25))
        upper.loc[mnar_mask] = float(observed.quantile(0.95)) + 0.5 * std
        tipping.loc[mnar_mask] = float(observed.mean()) - 1.5 * std
        return lower, upper, tipping

    frame = _frame("total_debt_asof", _OBSERVED + [np.nan] * 5)
    try:
        BOUNDS_CONTRACT.check(one_direction)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the one-direction body.
        pass
    else:
        raise AssertionError("the clause accepted a single tipping direction")
    assert not _ensures_bounds(
        (frame, "total_debt_asof", _MASK), {}, one_direction(frame, "total_debt_asof", _MASK)
    ), "the clause accepted a debt tipping point below its own mean"
