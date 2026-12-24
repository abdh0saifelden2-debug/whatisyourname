"""R312: seventy-seventh contract -- `QualityReport.to_dict`, the report serialiser.

`save_quality_report` (R304) calls `report.to_dict()` per entity, so this is the shape the
written JSON carries. Measured rules:

* the dict has exactly the **8 keys** `total_rows`, `total_columns`,
  `overall_coverage_pct`, `passed`, `coverage_per_variable`, `missing_flag_issues`,
  `invalid_math_issues`, `look_ahead_violations`;
* the `coverage` field is serialised under the RENAMED key `coverage_per_variable` (not
  `coverage`), with each value rounded to **4 decimals**;
* `overall_coverage_pct` is rounded to 4 decimals too;
* the three issue lists are passed through unchanged (they are already JSON-able).

The discriminating case is the rename: a body emitting the dataclass field name `coverage`
would satisfy "the report serialised" and break every consumer that reads
`coverage_per_variable` (the saved JSON's key).
"""

from __future__ import annotations

from operator1.contracts import Contract
from operator1.quality.data_quality import QualityReport

_EXPECTED_KEYS = {
    "total_rows",
    "total_columns",
    "overall_coverage_pct",
    "passed",
    "coverage_per_variable",
    "missing_flag_issues",
    "invalid_math_issues",
    "look_ahead_violations",
}


def _report() -> QualityReport:
    return QualityReport(
        total_rows=10,
        total_columns=3,
        coverage={"a": 0.123456789, "b": 1.0},
        missing_flag_issues=[{"column": "a", "false_negatives": 1}],
        invalid_math_issues=[],
        look_ahead_violations=[{"entity": "x"}],
        overall_coverage_pct=12.3456789,
        passed=False,
    )


def _ensures_to_dict(args, _kwargs, result) -> bool:
    obj = args[0]
    if not isinstance(result, dict):
        return False
    if set(result) != _EXPECTED_KEYS:
        return False
    # the coverage map is renamed and its values rounded to 4 decimals
    cov = result["coverage_per_variable"]
    if not isinstance(cov, dict):
        return False
    for k, v in obj.coverage.items():
        if cov.get(k) != round(v, 4):
            return False
    # the pct is rounded to 4 decimals
    return result["overall_coverage_pct"] == round(obj.overall_coverage_pct, 4)


TO_DICT_CONTRACT = Contract(
    name="to_dict",
    requires=None,
    ensures=_ensures_to_dict,
    cases=((_report(),),),
)


def test_the_to_dict_contract_holds():
    assert TO_DICT_CONTRACT.check(QualityReport.to_dict) == len(TO_DICT_CONTRACT.cases)


def test_the_dict_has_the_eight_keys():
    got = _report().to_dict()
    assert set(got) == _EXPECTED_KEYS, set(got) ^ _EXPECTED_KEYS


def test_coverage_is_serialised_under_the_renamed_key():
    """The discriminating case: the JSON key is `coverage_per_variable`, not `coverage`."""
    got = _report().to_dict()
    assert "coverage_per_variable" in got
    assert "coverage" not in got, "the dataclass field name leaked into the serialised dict"


def test_the_coverage_values_are_rounded_to_four_decimals():
    got = _report().to_dict()
    assert got["coverage_per_variable"]["a"] == 0.1235
    assert got["coverage_per_variable"]["b"] == 1.0


def test_the_overall_percentage_is_rounded_to_four_decimals():
    assert _report().to_dict()["overall_coverage_pct"] == 12.3457


def test_the_issue_lists_pass_through_unchanged():
    got = _report().to_dict()
    assert got["missing_flag_issues"] == [{"column": "a", "false_negatives": 1}]
    assert got["invalid_math_issues"] == []
    assert got["look_ahead_violations"] == [{"entity": "x"}]


def test_a_default_report_serialises_to_the_zeroes():
    got = QualityReport().to_dict()
    assert set(got) == _EXPECTED_KEYS
    assert got["passed"] is True
    assert got["coverage_per_variable"] == {}
    assert got["overall_coverage_pct"] == 0.0


def test_the_contract_refuses_two_broken_bodies():
    def uses_the_field_name(report: QualityReport) -> dict:
        """`coverage` instead of `coverage_per_variable`: the key consumers read is gone."""
        return {
            "total_rows": report.total_rows,
            "total_columns": report.total_columns,
            "overall_coverage_pct": report.overall_coverage_pct,
            "passed": report.passed,
            "coverage": report.coverage,
            "missing_flag_issues": report.missing_flag_issues,
            "invalid_math_issues": report.invalid_math_issues,
            "look_ahead_violations": report.look_ahead_violations,
        }

    def drops_the_rounding(report: QualityReport) -> dict:
        """Full float repr: the saved JSON carries noise."""
        d = report.to_dict()
        d["overall_coverage_pct"] = report.overall_coverage_pct  # unrounded
        return d

    for broken in (uses_the_field_name, drops_the_rounding):
        got = broken(_report())
        assert TO_DICT_CONTRACT.ensures((_report(),), {}, got) is False, (
            f"the clause accepted a broken body: {broken.__name__}"
        )


def test_the_clause_holds_for_a_second_report():
    r = QualityReport(total_rows=1, total_columns=1, coverage={"z": 0.987654321})
    assert TO_DICT_CONTRACT.ensures((r,), {}, r.to_dict())
    assert r.to_dict()["coverage_per_variable"]["z"] == 0.9877
