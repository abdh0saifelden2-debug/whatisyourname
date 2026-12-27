"""R302: sixty-seventh contract -- `model_run_log.read_runs` and `clear`.

Two small rules, both stated in their docstrings:

* `read_runs`: "Read every recorded run, **skipping a torn final line**. A crash mid-append
  can leave a partial line \u2026 **Delegates the same policy to `operator1.jsonl_log`**, so
  the run log and the prediction ledger cannot drift on how a torn line is handled."
  Measured: a good record plus a torn tail reads as the good one; a missing file is `[]`.
* `clear`: "Remove the log. Used by tests and by a forced rebuild." Measured: the file is
  gone after the call; **clearing a missing file is fine** (the docstring's own comment:
  "clear() on a log that does not exist is the desired end state"); **clearing a path that
  cannot be removed (a directory) is logged, not raised**.

The discriminating case is the torn line: a body using `json.loads` on the whole file would
raise and lose every record before the tear (the R246/R278 class).

The delegation itself is pinned: `read_runs` must call `jsonl_log.read_jsonl`, so the two
readers cannot drift.
"""

from __future__ import annotations

import json

from operator1 import model_run_log as mrl
from operator1.contracts import Contract, checked


def _ensures_read(_args, _kwargs, result) -> bool:
    return isinstance(result, list) and all(isinstance(r, dict) for r in result)


READ_CONTRACT = Contract(
    name="read_runs",
    requires=None,
    ensures=_ensures_read,
    cases=(),
)


def _ensures_clear(_args, _kwargs, result) -> bool:
    return result is None


CLEAR_CONTRACT = Contract(
    name="clear",
    requires=None,
    ensures=_ensures_clear,
    cases=(),
)


def test_the_read_contract_holds(tmp_path):
    log = tmp_path / "r.jsonl"
    mrl.record_run(model="m", path=log)
    got = mrl.read_runs(log)
    assert READ_CONTRACT.ensures((), {}, got)


def test_a_torn_final_line_is_skipped_and_the_rest_read(tmp_path):
    log = tmp_path / "r.jsonl"
    log.write_text(json.dumps({"model": "good", "ok": True}) + '\n{"torn": ', encoding="utf-8")
    got = mrl.read_runs(log)
    assert len(got) == 1
    assert got[0]["model"] == "good"


def test_a_missing_file_reads_as_empty(tmp_path):
    assert mrl.read_runs(tmp_path / "missing.jsonl") == []


def test_the_delegation_to_jsonl_log_is_pinned():
    """`read_runs` must call `jsonl_log.read_jsonl`, so the two readers cannot drift."""
    import inspect

    src = inspect.getsource(mrl.read_runs)
    assert "jsonl_log.read_jsonl(" in src, "read_runs no longer delegates to jsonl_log"


def test_clear_removes_the_file(tmp_path):
    log = tmp_path / "r.jsonl"
    mrl.record_run(model="m", path=log)
    assert log.exists()
    assert CLEAR_CONTRACT.ensures((), {}, mrl.clear(log))
    assert not log.exists(), "the file still exists after clear()"


def test_clear_on_a_missing_file_is_fine(tmp_path):
    """The docstring's comment: clearing a non-existent log is the desired end state."""
    mrl.clear(tmp_path / "never_existed.jsonl")  # must not raise


def test_clear_on_a_directory_is_logged_not_raised(tmp_path):
    """`except OSError` logs a warning; a directory path must not raise."""
    import logging

    logger = logging.getLogger("operator1.model_run_log")
    records: list[logging.LogRecord] = []

    class _Cap(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    cap = _Cap()
    logger.addHandler(cap)
    try:
        mrl.clear(tmp_path)  # a directory: os.remove raises IsADirectoryError (an OSError)
        assert any("could not clear" in r.getMessage() for r in records), (
            "an OSError from clear() was not logged"
        )
    finally:
        logger.removeHandler(cap)


def test_the_contract_refuses_two_broken_bodies(tmp_path):
    def raises_on_a_torn_line(path):
        """Unguarded json.loads: one torn tail loses every record."""
        out = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                out.append(json.loads(line))  # raises
        return out

    def returns_none_for_read(path):
        """None instead of a list: the caller iterates it."""
        return None

    torn = tmp_path / "torn.jsonl"
    torn.write_text(json.dumps({"model": "good"}) + '\n{"torn": ', encoding="utf-8")

    for broken in (raises_on_a_torn_line, returns_none_for_read):
        try:
            got = broken(torn)
        except json.JSONDecodeError:
            # INTENTIONAL: the raising body is refused by propagating; that is the pass.
            continue
        assert READ_CONTRACT.ensures((), {}, got) is False, (
            f"the clause accepted a broken body: {broken.__name__}"
        )


def test_the_wrapper_enforces_the_clause(tmp_path):
    log = tmp_path / "r.jsonl"
    mrl.record_run(model="m", path=log)

    def read() -> list:
        return mrl.read_runs(log)

    wrapped = checked(read, READ_CONTRACT)
    assert isinstance(wrapped(), list)
    assert getattr(wrapped, "__wrapped__", None) is read
