"""R281: forty-seventh contract -- `model_run_log.record_failure`, the short failure path.

The docstring is one line: "Convenience wrapper for the failure case, so call sites stay
short." Its rule is that it is EXACTLY the failure shape of `record_run`:

* the returned entry has `ok: False` (the one field that makes it a failure);
* the same nine keys as a success record (schema_version, record_id, recorded_at,
  run_id, model, variable, frequency, ok, seconds, n_obs, error, metrics);
* the error is **truncated to 400 chars** (measured), and is recorded in the file so
  `summarise` counts it as a failure;
* it never raises (the write is best-effort, like every other record).

The discriminating case is `ok: False`: a convenience wrapper that forgot to flip it
would produce a record that `summarise` counts as a SUCCESS -- the failure would be
invisible in the very summary that answers "which models failed".
"""

from __future__ import annotations

from operator1 import model_run_log as mrl
from operator1.contracts import Contract, checked

_KEYS = {
    "schema_version",
    "record_id",
    "recorded_at",
    "run_id",
    "model",
    "variable",
    "frequency",
    "ok",
    "seconds",
    "n_obs",
    "error",
    "metrics",
}


def _ensures_failure(_args, _kwargs, result) -> bool:
    if not isinstance(result, dict):
        return False
    # 1. the shape matches a run record
    if set(result) != _KEYS:
        return False
    # 2. it IS a failure: this is the whole point of the wrapper
    if result.get("ok") is not False:
        return False
    # 3. the error is truncated to 400 chars and is a string
    if not isinstance(result["error"], str):
        return False
    return len(result["error"]) <= 400


FAILURE_CONTRACT = Contract(
    name="record_failure",
    requires=None,
    ensures=_ensures_failure,
    cases=(),
)


def test_the_failure_contract_holds(tmp_path):
    log = tmp_path / "runs.jsonl"
    got = mrl.record_failure(model="m", error="boom", path=log)
    assert FAILURE_CONTRACT.ensures((), {"model": "m", "error": "boom"}, got)
    assert getattr(mrl.record_failure, "__name__", "") == "record_failure"


def test_a_failure_record_is_ok_false_and_has_the_run_shape(tmp_path):
    log = tmp_path / "runs.jsonl"
    got = mrl.record_failure(model="m", error="boom", variable="v", frequency="D", path=log)
    assert got["ok"] is False
    assert set(got) == _KEYS, set(got) ^ _KEYS
    assert got["model"] == "m"
    assert got["error"] == "boom"
    assert got["variable"] == "v" and got["frequency"] == "D"


def test_the_error_is_truncated_to_400_chars(tmp_path):
    log = tmp_path / "runs.jsonl"
    got = mrl.record_failure(model="m", error="x" * 1000, path=log)
    assert len(got["error"]) == 400


def test_the_failure_reaches_the_file_and_summarise_counts_it(tmp_path):
    log = tmp_path / "runs.jsonl"
    mrl.record_failure(model="m", error="boom", path=log)
    recs = mrl.read_runs(log)
    assert len(recs) == 1
    assert recs[0]["ok"] is False
    assert mrl.summarise(recs)["n_failures"] == 1


def test_it_never_raises_on_an_unwritable_path(tmp_path):
    blocked = tmp_path / "afile"
    blocked.write_text("x", encoding="utf-8")
    mrl.record_failure(model="m", error="boom", path=blocked / "nested" / "runs.jsonl")
    # reaching here without an exception IS the assertion


def test_the_contract_refuses_two_broken_bodies():
    def records_it_as_a_success(model, error, path=None):
        """ok left True: the failure is invisible to summarise."""
        got = mrl.record_failure(model=model, error=error, path=path)
        got["ok"] = True
        return got

    def keeps_the_whole_error(model, error, path=None):
        """No 400-char cap: a megabyte traceback in the log."""
        got = mrl.record_failure(model=model, error=error, path=path)
        got["error"] = error
        return got

    # `record_failure` is keyword-only, so a Contract case cannot be passed positionally
    # and `check()` has NO cases to iterate (measured: `check(broken)` returned 0 without
    # ever calling the body). The discriminating check is `ensures` on the broken RESULT.
    for broken in (records_it_as_a_success, keeps_the_whole_error):
        got = broken("m", "x" * 1000)
        assert FAILURE_CONTRACT.ensures((), {}, got) is False, (
            f"the clause accepted a broken body: {broken.__name__}"
        )


def test_the_wrapper_enforces_the_clause(tmp_path):
    log = tmp_path / "runs.jsonl"
    wrapped = checked(mrl.record_failure, FAILURE_CONTRACT)
    got = wrapped(model="m", error="boom", path=log)
    assert got["ok"] is False
    assert getattr(wrapped, "__wrapped__", None) is not None
