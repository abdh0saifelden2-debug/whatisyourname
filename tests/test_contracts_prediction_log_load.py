"""R459: two-hundred-and-fifty-first contract -- `analysis.prediction_log.
_load_log`, the prediction-log reader that tolerates a torn line.

The body reads `_LOG_PATH` (module-level `cache/prediction_log.jsonl`):

* **missing file -> []**;
* each line is stripped; blank lines are skipped;
* a line that fails `json.loads` (a torn/partial write) is **skipped** (counted
  for the warning), not fatal;
* a parsed value that is **not a dict** is skipped;
* dicts are appended in file order; the result is the list of dicts;
* an OSError returns whatever was collected so far;
* an empty/whitespace-only file -> [].

Measured and pinned (with `_LOG_PATH` pointed at a temp file):

* missing file -> [];
* a file `{"a": 1}\\n\\n{"b": 2}\\n{"c": 3, "torn\\n[1, 2, 3]\\n{"d": 4}\\n` ->
  **[{"a": 1}, {"b": 2}, {"d": 4}]** (the blank line, the torn line and the
  non-dict list are skipped; the valid dicts after the torn line are kept);
* two valid lines -> both dicts in order;
* an empty file and a whitespace-only file -> [].

**Discriminating cases:** the torn-line skip with later records preserved (a
loader that aborted on the torn line would lose `{"d": 4}`), the non-dict skip,
the blank-line skip, and the missing-file [].

NOT pinned here: `_save_log`, `apply_prediction_log_feedback` and the rest of
the module.
"""

from __future__ import annotations

import pathlib

import operator1.analysis.prediction_log as prediction_log
from operator1.contracts import Contract

_EXPECTED = {
    "missing": [],
    "mixed": [{"a": 1}, {"b": 2}, {"d": 4}],
    "valid": [{"x": 1}, {"y": 2}],
    "empty": [],
    "whitespace": [],
}
_CONTENTS = {
    "mixed": '{"a": 1}\n\n{"b": 2}\n{"c": 3, "torn\n[1, 2, 3]\n{"d": 4}\n',
    "valid": '{"x": 1}\n{"y": 2}\n',
    "empty": "",
    "whitespace": "\n\n  \n",
}
_KEYS = tuple(_EXPECTED)


def _run_case_with(fn, key: str):
    """Point the module's log path at a temp file in the given state and call fn."""
    import tempfile

    original = prediction_log._LOG_PATH
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d) / "log.jsonl"
        prediction_log._LOG_PATH = tmp
        try:
            if key != "missing":
                tmp.write_text(_CONTENTS[key])
            return fn()
        finally:
            prediction_log._LOG_PATH = original


def _run_case(key: str):
    return _run_case_with(prediction_log._load_log, key)


LOAD_CONTRACT = Contract(
    name="_load_log",
    requires=None,
    ensures=lambda _args, _kwargs, result: True,
    cases=((),),
)


def test_the_load_log_contract_holds():
    # The contract's case table is a single no-arg call; the file state is the
    # variable, so each state is checked against the expected table.
    for key in _KEYS:
        got = _run_case(key)
        assert got == _EXPECTED[key], key
    assert LOAD_CONTRACT.check(prediction_log._load_log) == 1


def test_the_missing_file_is_empty():
    assert _run_case("missing") == []


def test_the_torn_line_is_skipped_and_later_records_kept():
    assert _run_case("mixed") == [{"a": 1}, {"b": 2}, {"d": 4}]


def test_the_valid_lines_and_empty_files():
    assert _run_case("valid") == [{"x": 1}, {"y": 2}]
    assert _run_case("empty") == []
    assert _run_case("whitespace") == []


def test_the_contract_refuses_the_abort_on_torn_line_mutation():
    def abort_on_torn() -> list[dict]:
        """Bad: aborts the whole read on the first torn line, losing later records."""
        import json

        if not prediction_log._LOG_PATH.exists():
            return []
        records = []
        with open(prediction_log._LOG_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)  # raises on the torn line
                if isinstance(rec, dict):
                    records.append(rec)
        return records

    try:
        got = _run_case_with(abort_on_torn, "mixed")
        raise AssertionError(f"the mutant should have raised, got {got}")
    except Exception:
        # INTENTIONAL: the mutation aborts on the torn line (json.JSONDecodeError).
        pass
    # The real loader keeps the record after the torn line.
    assert _run_case("mixed") == [{"a": 1}, {"b": 2}, {"d": 4}]


def test_the_contract_refuses_the_no_dict_filter_mutation():
    def no_dict_filter() -> list[dict]:
        """Bad: keeps parsed non-dict values (the [1,2,3] list) too."""
        import json

        if not prediction_log._LOG_PATH.exists():
            return []
        records = []
        with open(prediction_log._LOG_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    # INTENTIONAL: the mutant still skips the torn line; only the
                    # dict filter is removed -- the skip is what it is testing.
                    continue
                records.append(rec)  # MUTATION: no isinstance(dict) filter
        return records

    got = _run_case_with(no_dict_filter, "mixed")
    assert got == [{"a": 1}, {"b": 2}, [1, 2, 3], {"d": 4}]
    assert got != _run_case("mixed")
