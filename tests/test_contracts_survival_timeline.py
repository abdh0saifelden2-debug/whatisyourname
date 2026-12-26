"""R338: hundred-and-third contract -- `survival_timeline`: the six-mode classifier, the
scalar/vectorised parity, and the switch/duration helpers.

The module docstring states the modes and their meaning verbatim:

    **Survival modes:** 1. ``normal`` -- no survival flags active; 2. ``company_only`` --
    company survival flag active, country normal; 3. ``country_protected`` -- country
    survival flag active, company normal, BUT company is government-protected;
    4. ``country_exposed`` -- country survival flag active, company normal, company is
    NOT protected; 5. ``both_unprotected`` -- both company and country flags active ...

    **Additional computed columns:** ``switch_point`` -- 1 on days where the mode changes
    from the previous day, 0 otherwise; ``days_in_mode`` -- running counter of consecutive
    days in the current mode (resets at each switch point)

and `SURVIVAL_MODES` is the six-tuple `normal, company_only, country_protected,
country_exposed, both_unprotected, both_protected`.

Measured and pinned:

* **all eight flag combinations** map to one of the six modes (`000 normal`, `001
  normal`, `010 country_exposed`, `011 country_protected`, `100 company_only`,
  `101 company_only`, `110 both_unprotected`, `111 both_protected`) -- note the
  **protected flag only matters when the country flag is on**, which is what the
  docstring's "BUT company is government-protected" says;
* **scalar/vectorised parity**: `_classify_series` over the eight combinations in order
  equals `classify_survival_mode` applied to each -- the two implementations of one rule
  agree on every case;
* a **NaN flag is treated as 0** in the vectorised path (measured: a NaN company flag
  gives `normal`, a 1 gives `company_only`);
* `_compute_switch_points` is **1 on a change and 0 on the first row** (there is no
  previous mode to differ from);
* `_compute_days_in_mode` is **1 at the first row** and resets at each switch.

**The discriminating case is the protected flag's scope.** A body that consulted
`protected_flag` even when the country flag is off would still return a valid mode label
for every input and would turn a **company-only** survival day into a "protected" one --
which the mode list does not contain at all. The clause pins the eight combinations.

NOT pinned here: `_compute_semi_markov_exit`'s duration model and the enriched timeline
(`compute_enriched_survival_timeline`), which bridge to HMM regimes.
"""

from __future__ import annotations

import pandas as pd

from operator1.analysis.survival_timeline import (
    SURVIVAL_MODES,
    _classify_series,
    _compute_days_in_mode,
    _compute_switch_points,
    classify_survival_mode,
)
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=8, freq="D")
_COMBOS = [(cf, ct, p) for cf in (0, 1) for ct in (0, 1) for p in (0, 1)]


def _series(values: list[int]) -> pd.Series:
    return pd.Series(values, index=_INDEX[: len(values)], dtype="float64")


def _ensures_mode(args, _kwargs, result) -> bool:
    company_flag = bool(args[0])
    country_flag = bool(args[1])
    protected_flag = bool(args[2])
    if result not in SURVIVAL_MODES:
        return False
    # THE RULE: the protected flag only applies when the COUNTRY flag is on
    if not company_flag and not country_flag:
        return result == "normal"
    if company_flag and not country_flag:
        return result == "company_only"
    if not company_flag and country_flag:
        return result == ("country_protected" if protected_flag else "country_exposed")
    return result == ("both_protected" if protected_flag else "both_unprotected")


def _ensures_series(args, _kwargs, result) -> bool:
    company_flags, country_flags, protected_flags = args
    if not isinstance(result, pd.Series):
        return False
    if len(result) != len(company_flags):
        return False

    # the vectorised path does `fillna(0).astype(bool)`, so a NaN counts as 0 --
    # `value or 0` would NOT do that, because NaN is truthy.
    def _flag(series: pd.Series, i: int) -> int:
        value = series.iloc[i]
        return 0 if pd.isna(value) else int(bool(value))

    for i in range(len(company_flags)):
        expected = classify_survival_mode(
            _flag(company_flags, i),
            _flag(country_flags, i),
            _flag(protected_flags, i),
        )
        if result.iloc[i] != expected:
            return False
    return True


def _ensures_switch(args, _kwargs, result) -> bool:
    modes = args[0]
    if not isinstance(result, pd.Series):
        return False
    if len(result) != len(modes):
        return False
    if len(modes) and int(result.iloc[0]) != 0:
        return False
    for i in range(1, len(modes)):
        expected = 1 if modes.iloc[i] != modes.iloc[i - 1] else 0
        if int(result.iloc[i]) != expected:
            return False
    return True


def _ensures_days(args, _kwargs, result) -> bool:
    modes = args[0]
    if not isinstance(result, pd.Series):
        return False
    if len(result) != len(modes):
        return False
    run = 1
    for i in range(len(modes)):
        if i > 0 and modes.iloc[i] != modes.iloc[i - 1]:
            run = 1
        elif i > 0:
            run += 1
        if int(result.iloc[i]) != run:
            return False
    return True


_MODE_CASES = tuple(combo for combo in _COMBOS)
_SERIES_CASES = (
    (
        _series([c[0] for c in _COMBOS]),
        _series([c[1] for c in _COMBOS]),
        _series([c[2] for c in _COMBOS]),
    ),
    (
        _series([None, 1, 0, 0, 1, 1]),
        _series([0, 0, 1, 1, 1, 0]),
        _series([0, 0, 1, 0, 0, 1]),
    ),
)
_SWITCH_CASES = (
    (_series([0, 1, 0, 0, 1, 1]),),
    (_series([1, 1, 1]),),
)
_DAYS_CASES = (
    (_series([0, 1, 0, 0, 1, 1]),),
    (_series([1, 1, 1]),),
)

MODE_CONTRACT = Contract(
    name="classify_survival_mode", requires=None, ensures=_ensures_mode, cases=_MODE_CASES
)
SERIES_CONTRACT = Contract(
    name="_classify_series", requires=None, ensures=_ensures_series, cases=_SERIES_CASES
)
SWITCH_CONTRACT = Contract(
    name="_compute_switch_points", requires=None, ensures=_ensures_switch, cases=_SWITCH_CASES
)
DAYS_CONTRACT = Contract(
    name="_compute_days_in_mode", requires=None, ensures=_ensures_days, cases=_DAYS_CASES
)


def test_the_four_contracts_hold():
    assert MODE_CONTRACT.check(classify_survival_mode) == len(_MODE_CASES)
    assert SERIES_CONTRACT.check(_classify_series) == len(_SERIES_CASES)
    assert SWITCH_CONTRACT.check(_compute_switch_points) == len(_SWITCH_CASES)
    assert DAYS_CONTRACT.check(_compute_days_in_mode) == len(_DAYS_CASES)


def test_all_eight_combinations_map_to_the_six_documented_modes():
    expected = {
        (0, 0, 0): "normal",
        (0, 0, 1): "normal",
        (0, 1, 0): "country_exposed",
        (0, 1, 1): "country_protected",
        (1, 0, 0): "company_only",
        (1, 0, 1): "company_only",
        (1, 1, 0): "both_unprotected",
        (1, 1, 1): "both_protected",
    }
    for combo, mode in expected.items():
        assert classify_survival_mode(*combo) == mode, combo
        assert mode in SURVIVAL_MODES, mode
    assert len(SURVIVAL_MODES) == 6


def test_the_scalar_and_vectorised_paths_agree_on_every_combination():
    series = _classify_series(
        _series([c[0] for c in _COMBOS]),
        _series([c[1] for c in _COMBOS]),
        _series([c[2] for c in _COMBOS]),
    )
    scalar = [classify_survival_mode(*combo) for combo in _COMBOS]
    assert list(series) == scalar, list(series)


def test_a_nan_flag_is_treated_as_zero():
    got = _classify_series(
        _series([None, 1, 0]),
        _series([0, 0, 1]),
        _series([0, 0, 0]),
    )
    assert list(got) == ["normal", "company_only", "country_exposed"]


def test_the_switch_point_is_one_on_a_change_and_zero_on_the_first_row():
    modes = pd.Series(
        ["normal", "company_only", "country_protected", "country_exposed", "both_unprotected"],
        index=_INDEX[:5],
    )
    got = _compute_switch_points(modes)
    assert list(got) == [0, 1, 1, 1, 1]


def test_days_in_mode_resets_at_each_switch():
    modes = pd.Series(
        ["normal", "normal", "normal", "company_only", "company_only"], index=_INDEX[:5]
    )
    got = _compute_days_in_mode(modes)
    assert list(got) == [1, 2, 3, 1, 2]


def test_the_contract_refuses_a_body_that_consults_the_protected_flag_always():
    def always_protected(company_flag: int, country_flag: int, protected_flag: int) -> str:
        """The pre-contract shortcut: the protected flag wins even without a country flag."""
        if protected_flag:
            return "country_protected"
        return classify_survival_mode(company_flag, country_flag, 0)

    try:
        MODE_CONTRACT.check(always_protected)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the always-protected body.
        pass
    else:
        raise AssertionError("the clause accepted a body that ignores the country flag")
    assert not _ensures_mode((1, 0, 1), {}, always_protected(1, 0, 1)), (
        "the clause accepted country_protected for a company-only day"
    )
