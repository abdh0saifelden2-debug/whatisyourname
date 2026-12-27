"""R291: fifty-seventh contract -- `model_run_log.record_run`, the record writer.

The docstring: "Append one model-attempt record and return it. Never raises. A failure to
record must not be able to abort a run that otherwise succeeded -- same rule the
prediction ledger follows."

Measured rules the clause pins, from the entry dict:

* the **12-key record shape**: schema_version, record_id, recorded_at, run_id, model,
  variable, frequency, ok, seconds, n_obs, error, metrics;
* `schema_version == SCHEMA_VERSION`; `record_id` is a 32-char `uuid4().hex`;
  `recorded_at` is an ISO timestamp;
* `error` is **truncated to 400 chars**; `seconds` is `float(seconds)` or None
  (`0` becomes `0.0`); `n_obs` is `int(n_obs)` or None; `ok` is `bool(ok)`;
* the returned dict IS what was appended (read back from the file equal to it);
* **never raises** on an unwritable path.

The discriminating case is the coercion/caps: a body storing a raw 1000-char error, or
`seconds` as the string `"1.5"`, would satisfy "a record was written" and break
`summarise`'s numeric handling (R273 relies on `isinstance(secs, (int, float))`).
"""

from __future__ import annotations

import re

from operator1 import model_run_log as mrl
from operator1.contracts import Contract, checked

_KEYS = frozenset(
    {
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
)
_UUID_HEX = re.compile(r"^[0-9a-f]{32}$")


def _ensures_record_run(_args, _kwargs, result) -> bool:
    if not isinstance(result, dict):
        return False
    # 1. the record shape
    if set(result) != _KEYS:
        return False
    # 2. schema + identity fields
    if result["schema_version"] != mrl.SCHEMA_VERSION:
        return False
    if not _UUID_HEX.match(result["record_id"]):
        return False
    if not isinstance(result["recorded_at"], str) or "T" not in result["recorded_at"]:
        return False
    # 3. the coercions and caps
    if len(result["error"]) > 400:
        return False
    if result["seconds"] is not None and not isinstance(result["seconds"], float):
        return False
    if result["n_obs"] is not None and not isinstance(result["n_obs"], int):
        return False
    return isinstance(result["ok"], bool)


RUN_CONTRACT = Contract(
    name="record_run",
    requires=None,
    ensures=_ensures_record_run,
    cases=(),
)


def test_the_record_run_contract_holds(tmp_path):
    got = mrl.record_run(model="m", path=tmp_path / "r.jsonl")
    assert RUN_CONTRACT.ensures((), {}, got)


def test_the_record_has_the_twelve_key_shape(tmp_path):
    got = mrl.record_run(model="m", path=tmp_path / "r.jsonl")
    assert set(got) == _KEYS, set(got) ^ _KEYS


def test_identity_fields_have_the_documented_shape(tmp_path):
    got = mrl.record_run(model="m", path=tmp_path / "r.jsonl")
    assert got["schema_version"] == mrl.SCHEMA_VERSION
    assert _UUID_HEX.match(got["record_id"]), got["record_id"]
    assert "T" in got["recorded_at"]


def test_the_error_is_capped_at_400_chars(tmp_path):
    got = mrl.record_run(model="m", error="x" * 500, path=tmp_path / "r.jsonl")
    assert len(got["error"]) == 400


def test_seconds_and_n_obs_are_coerced(tmp_path):
    got = mrl.record_run(model="m", seconds=0, n_obs=3, path=tmp_path / "r.jsonl")
    assert got["seconds"] == 0.0 and isinstance(got["seconds"], float)
    assert got["n_obs"] == 3 and isinstance(got["n_obs"], int)
    got2 = mrl.record_run(model="m", path=tmp_path / "r2.jsonl")
    assert got2["seconds"] is None and got2["n_obs"] is None


def test_the_returned_dict_is_what_was_appended(tmp_path):
    log = tmp_path / "r.jsonl"
    got = mrl.record_run(model="m", variable="v", path=log)
    recs = mrl.read_runs(log)
    assert len(recs) == 1
    assert recs[0] == got, "the returned record differs from the written one"


def test_it_never_raises_on_an_unwritable_path(tmp_path):
    blocked = tmp_path / "afile"
    blocked.write_text("x", encoding="utf-8")
    mrl.record_run(model="m", path=blocked / "nested" / "r.jsonl")
    # reaching here without an exception IS the assertion


def test_the_contract_refuses_two_broken_bodies():
    def keeps_the_whole_error(model="m", path=None):
        """A 1000-char error stored in full."""
        got = mrl.record_run(model=model, error="x" * 1000, path=path)
        got["error"] = "x" * 1000
        return got

    def stores_seconds_as_a_string(model="m", path=None):
        """`"1.5"` instead of 1.5: `summarise`'s isinstance(secs, (int, float)) misses it."""
        got = mrl.record_run(model=model, seconds=1.5, path=path)
        got["seconds"] = "1.5"
        return got

    for broken in (keeps_the_whole_error, stores_seconds_as_a_string):
        got = broken()
        assert RUN_CONTRACT.ensures((), {}, got) is False, (
            f"the clause accepted a broken body: {broken.__name__}"
        )


def test_the_wrapper_enforces_the_clause(tmp_path):
    wrapped = checked(mrl.record_run, RUN_CONTRACT)
    got = wrapped(model="m", path=tmp_path / "w.jsonl")
    assert set(got) == _KEYS
    assert getattr(wrapped, "__wrapped__", None) is not None
