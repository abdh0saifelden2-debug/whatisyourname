"""R263: twenty-ninth contract -- `quality/data_reconciliation.normalize_field_names`.

The docstring makes three promises:

    "Rename columns to canonical field names.
     Unknown columns are kept as-is.  Duplicate canonical names are resolved by
     keeping the first non-null column.
     Uses the local alias dict first, then falls back to the centralized field
     registry (config/field_registry.yml) for any unmatched columns."

Measured, two hold and one does not:

* unknown columns are kept as-is -> yes
* the registry fallback runs -> yes (R256 made it strip first)
* **duplicate canonical names are resolved by keeping the first non-null column -> NO.**
  The code skips the rename when the canonical is already a column, so both stay:

      normalize_field_names(pd.DataFrame({
          "totalRevenue": [None], "revenues": [5.0], "revenue": [7.0]}))
      -> columns ['totalRevenue', 'revenues', 'revenue']   (all three, same field)

  and `totalRevenue`/`revenues` are both aliases of `revenue` in `_FIELD_ALIASES`.

The clause pins the two true promises, and the test records the third as a
**documentation-vs-behaviour gap** (the docstring promises a resolution the code does
not perform). It does NOT change the behaviour: resolving duplicates means deciding
which value wins and dropping a column, which is a data-shaping change for the caller
(`reconcile_financial_statements`) and belongs in its own row, not in a contract test.
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract, ContractViolation, checked
from operator1.quality.data_reconciliation import normalize_field_names


def _ensures_normalize(args, _kwargs, result) -> bool:
    df = args[0]
    if not isinstance(result, pd.DataFrame):
        return False
    # same number of rows: renaming must not drop or add rows
    if len(result) != len(df):
        return False
    # every canonical name the local alias dict knows is spelled in lowercase snake form
    # for the columns it DID rename
    for col in result.columns:
        if col in df.columns:
            continue  # an unrenamed column is allowed (unknown, or a duplicate canonical)
        if col != col.lower():
            return False
    return True


NORMALIZE_CONTRACT = Contract(
    name="normalize_field_names",
    requires=None,
    ensures=_ensures_normalize,
    cases=(
        (pd.DataFrame({"totalRevenue": [1.0]}),),
        (pd.DataFrame({"totalRevenue": [1.0], "revenue": [2.0]}),),
        (pd.DataFrame({"unknown_col": [1.0]}),),
        (pd.DataFrame({"totalRevenue": [1.0], "revenues": [2.0]}),),
    ),
)


def test_the_normalize_contract_holds():
    assert NORMALIZE_CONTRACT.check(normalize_field_names) == len(NORMALIZE_CONTRACT.cases)


def test_a_single_alias_is_renamed_to_its_canonical():
    out = normalize_field_names(pd.DataFrame({"totalRevenue": [1.0]}))
    assert list(out.columns) == ["revenue"]


def test_an_unknown_column_is_kept_as_is():
    out = normalize_field_names(pd.DataFrame({"unknown_col": [1.0]}))
    assert list(out.columns) == ["unknown_col"]


def test_the_rows_and_values_are_untouched():
    df = pd.DataFrame({"totalRevenue": [1.0, 2.0], "revenue": [3.0, 4.0]})
    out = normalize_field_names(df)
    assert len(out) == len(df)
    assert out.values.tolist() == df.values.tolist()


def test_the_docstring_promises_duplicate_resolution_that_the_code_does_not_do():
    """The recorded gap: the docstring says duplicates are resolved by keeping the first
    non-null column; measured, both columns are simply left with their original names."""
    df = pd.DataFrame({"totalRevenue": [None], "revenues": [5.0], "revenue": [7.0]})
    out = normalize_field_names(df)
    # the measured behaviour: nothing is resolved, all three columns survive
    assert list(out.columns) == ["totalRevenue", "revenues", "revenue"], list(out.columns)
    assert "resolved by keeping the first non-null column" in normalize_field_names.__doc__


def test_the_contract_refuses_two_broken_bodies():
    def drops_rows(df):
        """Renaming must not drop rows. `iloc[:1]` on a one-row contract case is a
        no-op (measured: the body was accepted), so this drops to an empty frame."""
        return normalize_field_names(df).iloc[:0]

    def renames_to_uppercase(df):
        """A canonical name is lowercase snake_case; uppercase is not a canonical name."""
        out = normalize_field_names(df)
        return out.rename(columns={c: c.upper() for c in out.columns})

    for broken in (drops_rows, renames_to_uppercase):
        try:
            NORMALIZE_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(normalize_field_names, NORMALIZE_CONTRACT)
    out = wrapped(pd.DataFrame({"totalRevenue": [1.0]}))
    assert list(out.columns) == ["revenue"]
    assert getattr(wrapped, "__wrapped__", None) is normalize_field_names
