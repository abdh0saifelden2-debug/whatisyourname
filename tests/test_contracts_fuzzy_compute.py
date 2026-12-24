"""R316: eighty-first contract -- `compute_fuzzy_protection`, the aggregation and floor.

The docstring and the code state several rules; the ones pinned here:

* the output DataFrame is the INPUT COPY augmented with `fuzzy_sector_score`,
  `fuzzy_economic_score`, `fuzzy_policy_score`, `fuzzy_protection_degree`,
  `fuzzy_protection_label`, and `country_protected_flag` (backward-compatible binary);
* **parent protection floor**: when `parent_sector` is given,
  `parent_floor = _sector_membership(parent_sector) * 0.7`, applied as a `clip(lower=...)`
  **only when `parent_floor > 0.1`** (measured: defense -> 0.7 floor, and the degree is
  clipped up to it);
* the **binary flag** `country_protected_flag` is `degree >= 0.5` (1 or 0);
* the label is `_label_from_degree` per row (R313's thresholds);
* the ORIGINAL columns are preserved (a copy, the cache is not mutated).

NOT pinned here (deliberately): which of the two engines computes the degree. Ledger R158
records that Mamdani (skfuzzy+networkx) and the fuzzy-OR fallback DISAGREE on the same
inputs, that which one runs is decided by an undeclared dependency, and that it is pinned
by `tests/test_fuzzy_protection_engine.py` instead -- choosing an engine changes published
numbers (rules 6-8). So this contract asserts the SHAPE, the FLOOR and the FLAG, which are
engine-independent.

The discriminating case is the floor threshold: a body applying the floor unconditionally
would raise a low-scoring parent's floor into a protection it does not confer.
"""

from __future__ import annotations

import pandas as pd

from operator1.analysis.fuzzy_protection import (
    _sector_membership,
    compute_fuzzy_protection,
)
from operator1.contracts import Contract

_NEW_COLS = (
    "fuzzy_sector_score",
    "fuzzy_economic_score",
    "fuzzy_policy_score",
    "fuzzy_protection_degree",
    "fuzzy_protection_label",
    "country_protected_flag",
)


def _frame() -> pd.DataFrame:
    return pd.DataFrame({"market_cap": [1e9, 1e9, 1e9], "keep": [1, 2, 3]})


def _ensures_compute(args, kwargs, result) -> bool:
    cache = args[0]
    if not isinstance(result, pd.DataFrame):
        return False
    # the new columns are present and the original ones preserved
    if not set(_NEW_COLS) <= set(result.columns):
        return False
    if not set(cache.columns) <= set(result.columns):
        return False
    if len(result) != len(cache):
        return False
    # the binary flag matches the 0.5 threshold on every row
    flag = result["country_protected_flag"]
    deg = result["fuzzy_protection_degree"]
    if not bool(((deg >= 0.5).astype(int) == flag).all()):
        return False
    # the degree is in [0, 1]
    return bool(deg.between(0.0, 1.0).all())


COMPUTE_CONTRACT = Contract(
    name="compute_fuzzy_protection",
    requires=None,
    ensures=_ensures_compute,
    cases=((_frame(),),),
)


def test_the_compute_contract_holds():
    assert COMPUTE_CONTRACT.check(compute_fuzzy_protection) == len(COMPUTE_CONTRACT.cases)


def test_the_output_is_a_copy_with_the_new_columns():
    df = _frame()
    got = compute_fuzzy_protection(df, sector="zzz", gdp=1e12)
    assert set(_NEW_COLS) <= set(got.columns)
    assert "keep" in got.columns
    assert "fuzzy_protection_degree" not in df.columns, "the input frame was mutated"


def test_the_binary_flag_is_the_half_threshold():
    got = compute_fuzzy_protection(_frame(), sector="defense", gdp=1e12)
    for deg, flag in zip(
        got["fuzzy_protection_degree"], got["country_protected_flag"], strict=True
    ):
        assert int(flag) == int(deg >= 0.5), (deg, flag)


def test_the_parent_floor_is_seventy_percent_of_the_parent_score():
    got = compute_fuzzy_protection(_frame(), sector="zzz", gdp=1e12, parent_sector="defense")
    expected_floor = _sector_membership("defense") * 0.7
    assert abs(float(got["fuzzy_parent_protection_floor"].iloc[0]) - expected_floor) < 1e-12
    # the degree is clipped UP to the floor
    assert bool((got["fuzzy_protection_degree"] >= expected_floor - 1e-12).all())


def test_a_parent_floor_below_one_tenth_is_not_applied():
    """The floor applies only when `parent_floor > 0.1` (the sector score must exceed ~0.143)."""
    low_parent = None
    for name in ("media", "entertainment"):
        if _sector_membership(name) * 0.7 <= 0.1:
            low_parent = name
            break
    if low_parent is None:
        return  # the table has no sector below the threshold; nothing to assert
    got = compute_fuzzy_protection(_frame(), sector="zzz", gdp=1e12, parent_sector=low_parent)
    assert "fuzzy_parent_protection_floor" not in got.columns, (
        f"a {low_parent} parent floor below 0.1 was applied"
    )


def test_the_label_is_the_degree_label_per_row():
    got = compute_fuzzy_protection(_frame(), sector="defense", gdp=1e12)
    for deg, label in zip(
        got["fuzzy_protection_degree"], got["fuzzy_protection_label"], strict=True
    ):
        expected = (
            "strongly_protected"
            if deg >= 0.8
            else "moderately_protected"
            if deg >= 0.5
            else "weakly_protected"
            if deg >= 0.25
            else "unprotected"
        )
        assert label == expected, (deg, label)


def test_a_missing_market_cap_or_gdp_zeroes_the_economic_score():
    got = compute_fuzzy_protection(_frame(), sector="zzz", gdp=None)
    assert bool((got["fuzzy_economic_score"] == 0.0).all())


def test_the_contract_refuses_two_broken_bodies():
    def mutates_the_input(cache, **kwargs) -> pd.DataFrame:
        """Writes the new columns into the caller's frame."""
        cache["fuzzy_protection_degree"] = 0.5
        return cache

    def flag_uses_a_different_threshold(cache, **kwargs) -> pd.DataFrame:
        """A 0.8 flag threshold instead of 0.5."""
        out = compute_fuzzy_protection(cache, **kwargs)
        out["country_protected_flag"] = (out["fuzzy_protection_degree"] >= 0.8).astype(int)
        return out

    # `utilities` scores 0.70, which lands BETWEEN 0.5 and 0.8 -- the only band where a
    # 0.8 flag threshold differs from the real 0.5 (measured: with `zzz` the degree is
    # 0.4 and both thresholds give 0, so the broken body was accepted).
    def frame() -> pd.DataFrame:
        return pd.DataFrame({"market_cap": [1e9], "keep": [1]})

    for broken in (mutates_the_input, flag_uses_a_different_threshold):
        got = broken(frame(), sector="utilities", gdp=1e12)
        assert COMPUTE_CONTRACT.ensures((frame(),), {}, got) is False, (
            f"the clause accepted a broken body: {broken.__name__}"
        )


def test_the_clause_holds_for_a_second_sector():
    got = compute_fuzzy_protection(_frame(), sector="utilities", gdp=1e12)
    assert COMPUTE_CONTRACT.ensures((_frame(),), {}, got)
    assert float(got["fuzzy_sector_score"].iloc[0]) == _sector_membership("utilities")
