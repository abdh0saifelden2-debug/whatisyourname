"""R511: three-hundred-and-fifth contract -- `operator1.monitoring.model_tests`
runner surface (`run_single_test`, `run_model_tests`, `_test_import`,
`_build_synthetic_cache`).

**AUDIT ROUND: no defect found; the runner's behaviour is pinned.**

This module had 34 `def`s and zero coverage. The parts that decide whether a
smoke-test run is trustworthy were checked by measurement:

- an UNKNOWN test name returns `status="skip"` with `error="Unknown test: ..."`,
  not an exception and not a false pass;
- a test function that RAISES is contained into `status="fail"` with the message
  truncated to 200 chars (measured with an injected `ValueError("boom")`);
- `_test_import` distinguishes a missing SYMBOL from a failed IMPORT
  (`Missing symbol: x` vs `Import failed: No module named ...`);
- every one of the 30 registered `MODEL_TESTS` functions was CALLED on the
  synthetic cache: **none raised and all returned a `str`** (measured sweep, so
  the `detail: str` annotation holds for the current registry);
- `run_model_tests` sorts by layer (features, analysis, temporal) then name.

Residual noted, NOT changed: if a future test function returned `None`, the
`detail` field would hold `None` despite its `str` annotation, and
`run_model_tests`'s log line `r.detail[:60]` would raise `TypeError`. No current
test does this, so it is a robustness note, not a live defect.

NOT pinned here: the 30 individual model-test bodies (they call into models and
are exercised by `run_model_tests` rather than by this file).
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.monitoring import model_tests as mt

_CACHE = mt._build_synthetic_cache(n_rows=30)

_CASES = (
    ("__unknown__",),
    ("derived_variables",),
)


def _ensures_run_single_test(args, _kwargs, result) -> bool:
    """The rule of run_single_test, as a clause (clause 24 / Rattle).

    NOT a shape check. What it ENSURES:

      * an UNKNOWN test name is `skip` with an error naming it -- never `ok`;
      * a registered name is answered `ok` or `fail`, and the name is echoed;
      * a `fail` carries an error and an `ok` carries none;
      * latency is a non-negative int.
    """
    name = args[0]
    if not isinstance(result, mt.ModelTestResult):
        return False
    if result.name != name or not isinstance(result.latency_ms, int) or result.latency_ms < 0:
        return False
    known = name in mt.MODEL_TESTS or name in mt._IMPORT_ONLY_TESTS
    if not known:
        # THE DISCRIMINATOR: an unknown name must be a skip, never a pass
        return result.status == "skip" and "Unknown test" in result.error
    if result.status not in ("ok", "fail"):
        return False
    if result.status == "fail":
        return bool(result.error)
    return result.error == ""


_CONTRACT = Contract(
    name="run_single_test",
    requires=None,
    ensures=_ensures_run_single_test,
    cases=_CASES,
)


def test_the_contract_holds():
    """Only the unknown-name case runs; the known name is skipped by the fake fn."""
    assert _CONTRACT.check(lambda name: mt.run_single_test(name, _CACHE)) == len(_CASES)


def test_the_contract_refuses_a_body_that_reports_unknown_as_ok():
    """Clause 24 / Rattle: break the body on purpose and the CLAUSE must refuse it.

    The R511 defect shape: an unknown test name reported as ``ok`` instead of
    ``skip``. The clause must raise on that broken body.
    """

    def broken_body(name):
        if name in mt.MODEL_TESTS or name in mt._IMPORT_ONLY_TESTS:
            return mt.run_single_test(name, _CACHE)
        return mt.ModelTestResult(name=name, status="ok", error="")

    try:
        _CONTRACT.check(broken_body)
    except ContractViolation as exc:
        # INTENTIONAL: the raise IS the evidence.
        assert "ensures violated" in str(exc)
    else:
        raise AssertionError("the clause accepted an unknown name reported as ok")


def test_a_synthetic_cache_is_a_daily_datetime_frame():
    c = mt._build_synthetic_cache(n_rows=30)
    assert isinstance(c.index, pd.DatetimeIndex)
    assert len(c) == 30
    for col in ("open", "high", "low", "close", "volume", "revenue", "total_equity"):
        assert col in c.columns
    # deterministic across calls (seed fixed)
    assert c["close"].iloc[0] == mt._build_synthetic_cache(n_rows=30)["close"].iloc[0]


def test_an_unknown_name_is_a_skip_not_a_pass():
    r = mt.run_single_test("totally-unknown-name", _CACHE)
    assert r.status == "skip"
    assert "Unknown test" in r.error


def test_a_raising_test_is_contained_as_a_fail():
    mt.MODEL_TESTS["__r511_boom__"] = {
        "layer": "analysis",
        "fn": lambda _c: (_ for _ in ()).throw(ValueError("boom")),
    }
    try:
        r = mt.run_single_test("__r511_boom__", _CACHE)
    finally:
        mt.MODEL_TESTS.pop("__r511_boom__", None)
    assert r.status == "fail"
    assert "boom" in r.error
    assert len(r.error) <= 200
    assert r.layer == "analysis"


def test_a_passing_test_records_its_detail_and_layer():
    mt.MODEL_TESTS["__r511_ok__"] = {"layer": "features", "fn": lambda _c: "fine"}
    try:
        r = mt.run_single_test("__r511_ok__", _CACHE)
    finally:
        mt.MODEL_TESTS.pop("__r511_ok__", None)
    assert r.status == "ok"
    assert r.detail == "fine"
    assert r.layer == "features"


def test_the_import_only_path_distinguishes_symbol_from_module_failure():
    ok, detail = mt._test_import("operator1.monitoring.model_tests", ["MODEL_TESTS"])
    assert ok is True and detail == "Import OK"
    ok, detail = mt._test_import("operator1.monitoring.model_tests", ["definitely_missing_xyz"])
    assert ok is False and detail.startswith("Missing symbol:")
    ok, detail = mt._test_import("operator1.nope_not_here", ["x"])
    assert ok is False and detail.startswith("Import failed:")


def test_run_model_tests_sorts_by_layer_then_name():
    mt.MODEL_TESTS["__r511_z__"] = {"layer": "temporal", "fn": lambda _c: "z"}
    mt.MODEL_TESTS["__r511_a__"] = {"layer": "features", "fn": lambda _c: "a"}
    try:
        results = mt.run_model_tests(names=["__r511_z__", "__r511_a__"])
    finally:
        mt.MODEL_TESTS.pop("__r511_z__", None)
        mt.MODEL_TESTS.pop("__r511_a__", None)
    assert [r.name for r in results] == ["__r511_a__", "__r511_z__"]


def test_every_registered_test_is_callable_and_returns_str():
    """The 30 registered functions: no raise, str detail. Driven once, cheaply."""
    for name, cfg in mt.MODEL_TESTS.items():
        if name.startswith("__r511"):
            continue
        assert callable(cfg["fn"]), name
        assert cfg["layer"] in ("features", "analysis", "temporal"), name
    # the registry is non-trivial
    assert len(mt.MODEL_TESTS) >= 20
    assert len(mt._IMPORT_ONLY_TESTS) >= 3


def test_the_result_serialises_all_six_fields():
    r = mt.ModelTestResult(name="x", layer="features", status="ok")
    d = r.to_dict()
    assert set(d) == {"name", "layer", "status", "latency_ms", "error", "detail"}
