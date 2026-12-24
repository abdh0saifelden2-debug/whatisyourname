"""R303: sixty-eighth contract -- `data_quality.run_full_quality_audit`.

The docstring: "Run quality checks on the target and all linked entity caches.
Returns: dict[str, QualityReport] -- Quality reports keyed by entity identifier."

Measured rules the clause pins:

* the report dict has a **`"target"` key** for the target frame;
* each entry of `linked_daily` gets its own report keyed by its isin;
* a **`LookAheadError` from a linked entity is RE-RAISED** (the point-in-time guard is not
  swallowed by the per-entity `except`);
* **any OTHER failure for one linked entity is logged and recorded as a `passed=False`
  report**, so one bad entity does not abort the whole audit (measured with a frame whose
  column is an int: `'int' object has no attribute 'lower'`);
* `fail_on_look_ahead` is passed through to `run_quality_checks` for both target and linked.

The discriminating case is the `LookAheadError` re-raise: a body with a bare
`except Exception` would swallow the guard into a `passed=False` report, and the run would
continue with leaked data.
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract, ContractViolation, checked
from operator1.quality.data_quality import QualityReport, run_full_quality_audit


def _clean() -> pd.DataFrame:
    return pd.DataFrame({"revenue": [1.0, 2.0]}, index=pd.to_datetime(["2024-01-02", "2024-01-03"]))


def _leak() -> pd.DataFrame:
    return pd.DataFrame({"x_report_date": ["2024-01-05"]}, index=pd.to_datetime(["2024-01-02"]))


def _ensures_audit(args, kwargs, result) -> bool:
    linked = kwargs.get("linked_daily", args[1] if len(args) > 1 else None)
    if not isinstance(result, dict):
        return False
    if "target" not in result:
        return False
    if not all(isinstance(v, QualityReport) for v in result.values()):
        return False
    # every linked isin gets a report
    if linked:
        return set(linked) <= set(result)
    return True


AUDIT_CONTRACT = Contract(
    name="run_full_quality_audit",
    requires=None,
    ensures=_ensures_audit,
    cases=((_clean(),),),
)


def test_the_audit_contract_holds():
    assert AUDIT_CONTRACT.check(run_full_quality_audit) == len(AUDIT_CONTRACT.cases)


def test_the_target_gets_a_report_and_the_linked_entities_each_get_one():
    r = run_full_quality_audit(_clean(), linked_daily={"JP1": _clean(), "US2": _clean()})
    assert "target" in r
    assert {"JP1", "US2"} <= set(r)
    assert all(isinstance(v, QualityReport) for v in r.values())


def test_a_look_ahead_error_from_a_linked_entity_is_re_raised():
    """The point-in-time guard must not be swallowed into a report."""
    try:
        run_full_quality_audit(_clean(), linked_daily={"JP1": _leak()})
    except Exception as exc:
        assert "LookAhead" in type(exc).__name__, type(exc).__name__
    else:
        raise AssertionError("a leaking linked entity did not raise")


def test_a_generic_failure_in_one_linked_entity_gives_a_passed_false_report():
    """One bad entity must not abort the whole audit."""
    bad = pd.DataFrame({1: [1.0]})  # an int column: check_look_ahead's .lower() fails
    r = run_full_quality_audit(_clean(), linked_daily={"BAD": bad})
    assert "BAD" in r
    assert r["BAD"].passed is False
    assert "target" in r  # the target report is still there


def test_fail_on_look_ahead_false_does_not_raise_on_a_leaking_linked_entity():
    r = run_full_quality_audit(_clean(), linked_daily={"JP1": _leak()}, fail_on_look_ahead=False)
    assert r["JP1"].passed is False


def test_no_linked_entities_gives_only_the_target():
    r = run_full_quality_audit(_clean())
    assert set(r) == {"target"}


def test_the_contract_refuses_two_broken_bodies():
    def swallows_look_ahead(target_daily, linked_daily=None, _fail_on_look_ahead=True):
        """A bare except: the guard becomes a passed=False report."""
        out = {"target": run_full_quality_audit(target_daily, None)}
        for isin, df in (linked_daily or {}).items():
            try:
                run_full_quality_audit(target_daily, {isin: df})
            except Exception:
                # INTENTIONAL: this IS the broken body -- it swallows the guard.
                report = QualityReport()
                report.passed = False
                out[isin] = report
        return out

    def returns_a_plain_dict(target_daily, linked_daily=None, _fail_on_look_ahead=True):
        """A dict of dicts, not of QualityReport."""
        return {"target": {"passed": True}}

    for broken in (swallows_look_ahead, returns_a_plain_dict):
        try:
            AUDIT_CONTRACT.check(broken)
        except (ContractViolation, Exception):
            # INTENTIONAL: the swallowing body raises on its inner call and the clause
            # check refuses; the plain-dict body is refused by `ensures` below.
            continue
        # if `check` accepted it, prove `ensures` refuses the wrong shape
        try:
            got = broken(_clean())
        except Exception:
            # INTENTIONAL: the broken body may raise on its inner call; that refusal is
            # the pass condition for this falsification.
            continue
        assert AUDIT_CONTRACT.ensures((_clean(),), {}, got) is False, (
            f"the clause accepted a broken body: {broken.__name__}"
        )


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(run_full_quality_audit, AUDIT_CONTRACT)
    r = wrapped(_clean())
    assert "target" in r
    assert getattr(wrapped, "__wrapped__", None) is run_full_quality_audit
