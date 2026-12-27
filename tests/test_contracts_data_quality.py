"""R260: twenty-sixth contract -- `quality/data_quality.compute_coverage`.

The docstring is the whole rule:

    "Compute per-variable coverage (fraction of non-null values).
     variable_list: Optional list of variable names to check. Defaults to all numeric
     columns excluding flags.
     Returns: Variable name -> coverage fraction (0.0 to 1.0)."

Four properties a consumer (the report's data-quality section) relies on:

* the value is a **fraction in [0, 1]** -- not a percentage, not a count;
* **an empty frame gives 0.0** rather than a division by zero or NaN;
* **a variable named but absent from the frame gives 0.0** (not a KeyError);
* the default list **excludes the `is_missing_*` and `invalid_math_*` flag columns** --
  they are bookkeeping, and including them would dilute every coverage figure.

The falsification rebuilds a body that reports counts instead of fractions and one that
raises on a missing variable.
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract, ContractViolation, checked
from operator1.quality.data_quality import compute_coverage


def _frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "a": [1.0, None, 3.0],  # 2 of 3 non-null -> 0.6667
            "b": [float("nan")] * 3,  # float dtype, all NaN -> 0.0
            "c": [1.0, 2.0, 3.0],  # 1.0
            "is_missing_a": [0, 1, 0],  # a flag: excluded by default
            "invalid_math_c": [0, 0, 0],  # a flag: excluded by default
            "label": ["x", "y", "z"],  # non-numeric: excluded by default
        }
    )


def _ensures_coverage(args, _kwargs, result) -> bool:
    df = args[0]
    if not isinstance(result, dict):
        return False
    for name, value in result.items():
        if not isinstance(name, str):
            return False
        if not isinstance(value, float):
            return False
        # 1. a fraction in [0, 1]
        if not (0.0 <= value <= 1.0):
            return False
    # 2. every key is a column of the frame OR a requested-but-absent name
    requested = args[1] if len(args) > 1 and args[1] is not None else None
    if requested is not None:
        if set(result) != set(requested):
            return False
    else:
        if set(result) - set(df.columns):
            return False
        # 3. the flag columns are not in the default list
        for name in result:
            if name.startswith(("is_missing_", "invalid_math_")):
                return False
    return True


COVERAGE_CONTRACT = Contract(
    name="compute_coverage",
    requires=None,
    ensures=_ensures_coverage,
    cases=(
        (_frame(),),
        (_frame(), ["a", "b", "zzz"]),
        (pd.DataFrame({"a": []}),),
        (pd.DataFrame({"a": [1.0, 2.0]}),),
    ),
)


def test_the_coverage_contract_holds():
    assert COVERAGE_CONTRACT.check(compute_coverage) == len(COVERAGE_CONTRACT.cases)


def test_coverage_is_a_fraction_not_a_count():
    got = compute_coverage(_frame())
    assert got["a"] == 2 / 3, got["a"]
    assert got["b"] == 0.0
    assert got["c"] == 1.0
    for value in got.values():
        assert 0.0 <= value <= 1.0, value


def test_the_flag_columns_are_excluded_from_the_default_list():
    got = compute_coverage(_frame())
    assert "is_missing_a" not in got
    assert "invalid_math_c" not in got
    # non-numeric columns are excluded too
    assert "label" not in got


def test_an_empty_frame_gives_zero_not_nan_or_an_error():
    got = compute_coverage(pd.DataFrame({"a": []}))
    assert got == {"a": 0.0}, got


def test_a_named_but_absent_variable_gives_zero_not_a_keyerror():
    got = compute_coverage(_frame(), ["a", "does_not_exist"])
    assert got["a"] == 2 / 3
    assert got["does_not_exist"] == 0.0


def test_an_explicit_list_is_honoured_exactly():
    got = compute_coverage(_frame(), ["c", "b"])
    assert set(got) == {"c", "b"}, sorted(got)


def test_the_contract_refuses_two_broken_bodies():
    def returns_counts_not_fractions(df, variable_list=None):
        """A count (2) is out of [0, 1]: the report would print '2%' for 66%."""
        got = compute_coverage(df, variable_list)
        return {k: float(v * len(df)) for k, v in got.items()}

    def raises_on_a_missing_variable(df, variable_list=None):
        """A named-but-absent column must be 0.0, not a KeyError."""
        if variable_list is None:
            return compute_coverage(df)
        return {v: float(df[v].notna().sum() / len(df)) for v in variable_list}

    for broken in (returns_counts_not_fractions, raises_on_a_missing_variable):
        try:
            COVERAGE_CONTRACT.check(broken)
        except (ContractViolation, KeyError):
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught violation (or the KeyError the second body raises)
            # is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(compute_coverage, COVERAGE_CONTRACT)
    got = wrapped(_frame())
    assert got["c"] == 1.0
    assert getattr(wrapped, "__wrapped__", None) is compute_coverage
