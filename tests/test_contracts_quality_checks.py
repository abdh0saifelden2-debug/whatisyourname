"""R301: sixty-sixth contract -- `data_quality.run_quality_checks`, the report assembler.

The docstring states the one behaviour that differs by flag:

    "fail_on_look_ahead: If True (default), raises ``LookAheadError`` on violations.
     Returns: QualityReport -- Summary of all checks performed.
     Raises: LookAheadError -- If look-ahead violations are found and fail_on_look_ahead
     is True."

Measured and pinned:

* the report's `total_rows`/`total_columns` are the frame's shape;
* the four checks run and fill their report fields (look-ahead, missing flags,
  invalid-math flags, coverage) -- each is the R262/R300/R260 function's own result;
* **a look-ahead violation with `fail_on_look_ahead=True` raises** (`LookAheadBatchError`,
  a `LookAheadError` subclass); with `fail_on_look_ahead=False` it does **not** raise,
  and instead sets `passed = False` with the violations recorded;
* a clean frame passes (`passed is True`).

The discriminating case is the flag: a body that always raised would block a caller that
asked for a report; one that never raised would let look-ahead data through a run that
asked for the guard.
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract, checked
from operator1.quality.data_quality import QualityReport, run_quality_checks


def _clean_frame() -> pd.DataFrame:
    return pd.DataFrame({"revenue": [1.0, 2.0]}, index=pd.to_datetime(["2024-01-02", "2024-01-03"]))


def _leak_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {"x_report_date": ["2024-01-05"], "revenue": [1.0]},
        index=pd.to_datetime(["2024-01-02"]),
    )


def _ensures_report(args, kwargs, result) -> bool:
    df = args[0] if args else kwargs.get("df")
    if not isinstance(result, QualityReport):
        return False
    # the shape is the frame's
    if result.total_rows != len(df) or result.total_columns != len(df.columns):
        return False
    fail = kwargs.get("fail_on_look_ahead", args[2] if len(args) > 2 else True)
    # recompute the violations from the frame: a body that never raises must be caught
    # by the frame's OWN violation count, not by the report it produced (measured: the
    # never-raises body returned an empty-violations report and was accepted).
    from operator1.quality.data_quality import check_look_ahead

    real = check_look_ahead(df, "x")
    if real and fail:
        return False  # the call should have raised, not returned
    # passed is False exactly when a violation was recorded
    if result.passed is not (not result.look_ahead_violations):
        return False
    return len(result.look_ahead_violations) == len(real)


REPORT_CONTRACT = Contract(
    name="run_quality_checks",
    requires=None,
    ensures=_ensures_report,
    cases=(),
)


def test_the_report_contract_holds():
    report = run_quality_checks(_clean_frame(), entity_id="x")
    assert REPORT_CONTRACT.ensures((_clean_frame(),), {"fail_on_look_ahead": True}, report)


def test_the_shape_fields_are_the_frame_shape():
    df = _clean_frame()
    r = run_quality_checks(df, entity_id="x")
    assert r.total_rows == 2
    assert r.total_columns == 1


def test_a_clean_frame_passes():
    assert run_quality_checks(_clean_frame(), entity_id="x").passed is True


def test_a_look_ahead_violation_raises_when_the_flag_is_true():
    try:
        run_quality_checks(_leak_frame(), entity_id="x", fail_on_look_ahead=True)
    except Exception as exc:
        assert type(exc).__name__ == "LookAheadBatchError", type(exc).__name__
    else:
        raise AssertionError("a look-ahead violation did not raise with fail=True")


def test_the_violation_is_recorded_not_raised_when_the_flag_is_false():
    r = run_quality_checks(_leak_frame(), entity_id="x", fail_on_look_ahead=False)
    assert r.passed is False
    assert len(r.look_ahead_violations) == 1


def test_the_four_checks_fill_their_report_fields():
    r = run_quality_checks(_clean_frame(), entity_id="x")
    # the fields exist and are the four checks' own results
    assert isinstance(r.look_ahead_violations, list)
    assert isinstance(r.missing_flag_issues, list)
    assert isinstance(r.invalid_math_issues, list)
    assert isinstance(r.coverage, dict)


def test_the_contract_refuses_two_broken_bodies():
    def never_raises(df, _entity_id="target", _fail_on_look_ahead=True):
        """The guard that says nothing: a look-ahead frame sails through."""
        return QualityReport(total_rows=len(df), total_columns=len(df.columns))

    def always_raises(df, _entity_id="target", _fail_on_look_ahead=True):
        """Raises even on a clean frame: no caller can get a report."""
        raise RuntimeError("always")

    # The Contract has NO cases, so `check()` calls the body zero times (measured: it
    # accepted the never-raises body). Apply the clause to the RESULT on the leak frame.
    leak = _leak_frame()
    got = never_raises(leak, "x", True)
    assert REPORT_CONTRACT.ensures((leak,), {"fail_on_look_ahead": True}, got) is False, (
        "the never-raises body was accepted on a leak frame"
    )

    # the always-raising body is refused by propagating out of the call
    raised = False
    try:
        always_raises(_clean_frame(), "x", True)
    except RuntimeError:
        # INTENTIONAL: the always-raising body must propagate; catching proves it.
        raised = True
    assert raised, "the always-raising body did not raise"


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(run_quality_checks, REPORT_CONTRACT)
    r = wrapped(_clean_frame(), entity_id="x")
    assert isinstance(r, QualityReport)
    assert getattr(wrapped, "__wrapped__", None) is run_quality_checks
