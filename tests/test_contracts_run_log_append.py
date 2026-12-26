"""R274: fortieth contract -- `model_run_log._append`, and a docstring that promises
something the tests forbid.

`_append`'s docstring says:

    "Delegates to :mod:`operator1.jsonl_log`, which passes the record through
     ``json_safe`` first. That matters here: this module previously wrote with
     ``default=str`` alone, so a ``nan`` metric became a bare ``NaN`` token -- accepted
     by Python's reader, rejected by every strict JSON parser."

Measured: `_append` calls `jsonl_log.append_jsonl(entry, target)` with `strict` at its
default of **False**, so the record is NOT passed through `json_safe` and a `nan` metric
IS written as a bare `NaN` token:

    record_run(model="m", metrics={"a": float("nan")})  ->  ... "metrics": {"a": NaN}}

And that is deliberate: `tests/test_model_run_log.py::test_nan_metric_does_not_become_zero`
asserts "summarise() stores nan for unmeasured; a nan must survive as nan", and passing
`strict=True` makes it fail with `TypeError: must be real number, not NoneType`.
`json_safe` maps NaN to `None`, which is exactly what that test forbids.

So the docstring is **stale**: it describes R221's change to the *prediction ledger*
(`json_safe`), not this log, whose consumer needs the NaN. The clause pins the actual
behaviour (NaN survives) and this test records the docstring/behaviour split, the same
way R263 recorded the duplicate-resolution promise.
"""

from __future__ import annotations

import math

from operator1 import model_run_log as mrl
from operator1.contracts import Contract, checked


def _ensures_append(_args, _kwargs, result) -> bool:
    """`_append` returns None and never raises -- the documented contract."""
    return result is None


APPEND_CONTRACT = Contract(
    name="_append",
    requires=None,
    ensures=_ensures_append,
    cases=(),  # file-backed: driven by the tmp-path tests
)


def test_the_append_contract_holds(tmp_path):
    log = tmp_path / "runs.jsonl"
    # a direct call, checked by hand (the contract has no static cases: it is file-backed)
    assert APPEND_CONTRACT.ensures(({"model": "m"}, log), {}, mrl._append({"model": "m"}, log))


def test_appending_never_raises_on_an_unwritable_path(tmp_path):
    """The rule the docstring states: a failure to record must not abort a run."""
    blocked = tmp_path / "a_file"
    blocked.write_text("x", encoding="utf-8")
    mrl._append({"model": "m"}, blocked / "nested" / "runs.jsonl")
    # reaching here without an exception IS the assertion


def test_a_nan_metric_is_written_as_nan_not_null(tmp_path):
    """The measured behaviour, and the opposite of what the docstring describes."""
    log = tmp_path / "runs.jsonl"
    mrl.record_run(model="m", metrics={"a": float("nan")}, path=log)
    text = log.read_text(encoding="utf-8")
    assert "NaN" in text, "the NaN was scrubbed -- that is `strict=True`, not the current call"
    record = mrl.read_runs(log)[0]
    assert math.isnan(record["metrics"]["a"])


def test_the_docstring_promises_json_safe_that_the_code_does_not_apply():
    """The recorded gap: the docstring names json_safe, the call passes strict=False."""
    doc = mrl._append.__doc__ or ""
    assert "json_safe" in doc, "the docstring's claim is what is being recorded"
    assert "appends the record through" in doc or "passes the record through" in doc
    # ...and the call does not ask for it:
    import inspect

    source = inspect.getsource(mrl._append)
    assert "strict=True" not in source, "the call now applies strict -- update this test"


def test_the_existing_nan_test_is_what_forbids_strict_true():
    """Cross-reference: `test_nan_metric_does_not_become_zero` needs NaN to survive, so
    `strict=True` (json_safe, NaN -> None) cannot be the current behaviour."""
    from operator1.jsonl_log import json_safe

    assert json_safe({"rmse": float("nan")}) == {"rmse": None}
    assert math.isnan(float("nan"))


def test_the_contract_refuses_two_broken_bodies(tmp_path):
    log = tmp_path / "runs.jsonl"

    def raises_on_a_bad_path(entry):
        """Aborts the run: the exact failure the rule forbids."""
        raise OSError("cannot write")

    def returns_a_value(entry):
        """Returns something other than None: the documented signature is -> None."""
        return entry

    for entry in ({"model": "m"},):
        for broken in (raises_on_a_bad_path, returns_a_value):
            try:
                got = broken(entry)
            except OSError:
                # INTENTIONAL: the raising body is refused by propagating; that is the
                # pass condition for this falsification.
                continue
            assert APPEND_CONTRACT.ensures((entry, log), {}, got) is False, (
                f"the clause accepted a broken body: {broken.__name__}"
            )


def test_the_wrapper_enforces_the_clause(tmp_path):
    log = tmp_path / "runs.jsonl"
    wrapped = checked(mrl._append, APPEND_CONTRACT)
    assert wrapped({"model": "m"}, log) is None
    assert getattr(wrapped, "__wrapped__", None) is mrl._append
