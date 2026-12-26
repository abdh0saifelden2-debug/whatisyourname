"""R300: sixty-fifth contract -- the two flag audits in `quality/data_quality`.

Both docstrings state a two-direction consistency rule:

* `audit_missing_flags`: "For every column X that has a companion `is_missing_X`, confirm
  `is_missing_X == 1` wherever X is NaN, `is_missing_X == 0` wherever X is not NaN.
  Returns a list of issues found (empty if all flags are correct)." Measured: a missing
  flag (NaN with flag 0) is a `false_negative`; a flag 1 on a present value is a
  `false_positive`; a correct pair gives `[]`; a column WITHOUT a companion flag is simply
  skipped (not every column needs one).
* `audit_invalid_math_flags`: "when `invalid_math_X == 1`, the value of X is NaN."
  Measured: flag 1 on a present value is reported as
  `invalid_math_flagged_but_value_present`; a flag with no base column is skipped; a
  consistent frame gives `[]`.

The discriminating case is the **false-positive direction**: a body that only counts
"NaN but flag 0" passes every missing-flag test where the flag is merely absent, and
misses a flag that says missing on a value that is present.

The flags themselves are EXCLUDED from `compute_coverage`'s default column list (R260),
which is why both audits skip `is_missing_*`/`invalid_math_*` when scanning columns.
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract, ContractViolation, checked
from operator1.quality.data_quality import audit_invalid_math_flags, audit_missing_flags


def _ensures_missing_audit(args, _kwargs, result) -> bool:
    df = args[0]
    if not isinstance(result, list):
        return False
    if not all(isinstance(i, dict) for i in result):
        return False
    # every reported issue is a real mismatch and carries the counts
    for issue in result:
        if not {"column", "false_negatives", "false_positives", "total_rows"} <= set(issue):
            return False
        if issue["false_negatives"] + issue["false_positives"] == 0:
            return False
    # the reported columns AND the counts must match the frame (recomputed here)
    expected: dict[str, tuple[int, int]] = {}
    for col in df.columns:
        if col.startswith(("is_missing_", "invalid_math_")):
            continue
        flag = f"is_missing_{col}"
        if flag not in df.columns:
            continue
        missing = df[col].isna()
        fn = int((missing & (df[flag] == 0)).sum())
        fp = int((~missing & (df[flag] == 1)).sum())
        if fn or fp:
            expected[col] = (fn, fp)
    if {i["column"] for i in result} != set(expected):
        return False
    return all(
        (i["false_negatives"], i["false_positives"]) == expected[i["column"]] for i in result
    )


MISSING_AUDIT_CONTRACT = Contract(
    name="audit_missing_flags",
    requires=None,
    ensures=_ensures_missing_audit,
    cases=(
        (pd.DataFrame({"a": [1.0, None], "is_missing_a": [0, 0]}),),
        (pd.DataFrame({"a": [1.0, None], "is_missing_a": [0, 1]}),),
        (pd.DataFrame({"a": [1.0, None], "is_missing_a": [1, 0]}),),
        (pd.DataFrame({"no_flag": [1.0, None]}),),
    ),
)


def _ensures_math_audit(args, _kwargs, result) -> bool:
    df = args[0]
    if not isinstance(result, list):
        return False
    for issue in result:
        if not {"column", "invalid_math_flagged_but_value_present", "total_flagged"} <= set(issue):
            return False
        if issue["invalid_math_flagged_but_value_present"] == 0:
            return False
    # the reported columns are those where a flagged row has a present value
    flagged = {i["column"] for i in result}
    expected = set()
    for col in df.columns:
        if not col.startswith("invalid_math_"):
            continue
        base = col[len("invalid_math_") :]
        if base not in df.columns:
            continue
        if int(((df[col] == 1) & df[base].notna()).sum()) > 0:
            expected.add(base)
    return flagged == expected


MATH_AUDIT_CONTRACT = Contract(
    name="audit_invalid_math_flags",
    requires=None,
    ensures=_ensures_math_audit,
    cases=(
        (pd.DataFrame({"b": [5.0, 2.0], "invalid_math_b": [1, 0]}),),
        (pd.DataFrame({"b": [None, 2.0], "invalid_math_b": [1, 0]}),),
        (pd.DataFrame({"invalid_math_x": [1, 0]}),),
    ),
)


def test_the_missing_audit_contract_holds():
    assert MISSING_AUDIT_CONTRACT.check(audit_missing_flags) == len(MISSING_AUDIT_CONTRACT.cases)


def test_the_math_audit_contract_holds():
    assert MATH_AUDIT_CONTRACT.check(audit_invalid_math_flags) == len(MATH_AUDIT_CONTRACT.cases)


def test_a_missing_flag_with_a_nan_value_is_a_false_negative():
    got = audit_missing_flags(pd.DataFrame({"a": [1.0, None], "is_missing_a": [0, 0]}))
    assert len(got) == 1
    assert got[0]["column"] == "a"
    assert got[0]["false_negatives"] == 1
    assert got[0]["false_positives"] == 0


def test_a_flag_on_a_present_value_is_a_false_positive():
    """The discriminating direction: flag 1 where the value is present."""
    got = audit_missing_flags(pd.DataFrame({"a": [1.0, None], "is_missing_a": [1, 0]}))
    assert got[0]["false_positives"] == 1
    assert got[0]["false_negatives"] == 1


def test_correct_flags_give_no_issue():
    assert audit_missing_flags(pd.DataFrame({"a": [1.0, None], "is_missing_a": [0, 1]})) == []


def test_a_column_without_a_companion_flag_is_skipped():
    assert audit_missing_flags(pd.DataFrame({"no_flag": [1.0, None]})) == []


def test_an_invalid_math_flag_on_a_present_value_is_reported():
    got = audit_invalid_math_flags(pd.DataFrame({"b": [5.0, 2.0], "invalid_math_b": [1, 0]}))
    assert len(got) == 1
    assert got[0]["column"] == "b"
    assert got[0]["invalid_math_flagged_but_value_present"] == 1
    assert got[0]["total_flagged"] == 1


def test_a_consistent_invalid_math_flag_gives_no_issue():
    assert (
        audit_invalid_math_flags(pd.DataFrame({"b": [None, 2.0], "invalid_math_b": [1, 0]})) == []
    )


def test_an_orphan_invalid_math_flag_is_skipped():
    assert audit_invalid_math_flags(pd.DataFrame({"invalid_math_x": [1, 0]})) == []


def test_the_contract_refuses_two_broken_bodies():
    def only_false_negatives(df):
        """Counts NaN-with-flag-0 only: a false positive is never reported."""
        out = []
        for col in df.columns:
            if col.startswith(("is_missing_", "invalid_math_")):
                continue
            flag = f"is_missing_{col}"
            if flag not in df.columns:
                continue
            fn = int((df[col].isna() & (df[flag] == 0)).sum())
            if fn:
                out.append(
                    {
                        "column": col,
                        "false_negatives": fn,
                        "false_positives": 0,
                        "total_rows": len(df),
                    }
                )
        return out

    def reports_every_column(df):
        """Reports a column even when the flags are correct."""
        return [{"column": "a", "false_negatives": 1, "false_positives": 0, "total_rows": 2}]

    for broken in (only_false_negatives, reports_every_column):
        try:
            MISSING_AUDIT_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(audit_missing_flags, MISSING_AUDIT_CONTRACT)
    assert wrapped(pd.DataFrame({"a": [1.0, None], "is_missing_a": [0, 1]})) == []
    assert getattr(wrapped, "__wrapped__", None) is audit_missing_flags
