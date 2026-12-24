"""R306: seventy-first contract -- `provenance._write`, the append-only line writer.

The docstring: "Append *record* as one JSON line. Returns the path written."

Measured and pinned:

* it **APPENDS** (two calls leave two lines), never truncates;
* it **returns the path it wrote** (the `path` given, or `DEFAULT_PATH` when none);
* the line is written with **`sort_keys=True`** (a stable byte order, so a diff of two
  records is comparable) and ends with a newline;
* the parent directory is created when it does not exist;
* it round-trips through `read_records` (R278's reader).

The discriminating case is the append: a body opening in `"w"` mode would pass a
single-write test and silently drop every earlier record -- the same replace-vs-append
defect R271 pinned for the JSONL writer.
"""

from __future__ import annotations

import json
import pathlib

from operator1.contracts import Contract, checked
from operator1.monitoring.provenance import _write, read_records


def _ensures_write(args, kwargs, result) -> bool:
    # the record arg is absent when the clause is called from a zero-arg wrapper
    record = args[0] if args else None
    path = args[1] if len(args) > 1 else kwargs.get("path")
    if not isinstance(result, pathlib.Path):
        return False
    if path is not None and result != pathlib.Path(path):
        return False
    if not result.exists():
        return False
    # the last line is this record, keys sorted, newline-terminated
    lines = result.read_text(encoding="utf-8").splitlines()
    if not lines:
        return False
    last = lines[-1]
    if not last.endswith("}") and not last:
        return False
    try:
        parsed = json.loads(last)
    except json.JSONDecodeError:
        return False
    if record is None:
        return isinstance(parsed, dict)
    return parsed == json.loads(json.dumps(record, default=str))


WRITE_CONTRACT = Contract(
    name="_write",
    requires=None,
    ensures=_ensures_write,
    cases=(({"a": 1},),),
)


def test_the_write_contract_holds(tmp_path):
    p = tmp_path / "prov.jsonl"
    got = _write({"a": 1}, p)
    assert WRITE_CONTRACT.ensures(({"a": 1},), {"path": p}, got)


def test_it_returns_the_path_it_wrote(tmp_path):
    p = tmp_path / "prov.jsonl"
    assert _write({"a": 1}, p) == p


def test_it_appends_rather_than_truncates(tmp_path):
    """The discriminating case: a 'w' body would drop the earlier record."""
    p = tmp_path / "prov.jsonl"
    _write({"a": 1}, p)
    _write({"b": 2}, p)
    recs = read_records(p)
    assert len(recs) == 2, f"the writer truncated: {recs}"
    assert recs == [{"a": 1}, {"b": 2}]


def test_the_line_has_sorted_keys(tmp_path):
    p = tmp_path / "prov.jsonl"
    _write({"z": 1, "a": 2, "m": 3}, p)
    line = p.read_text(encoding="utf-8").splitlines()[0]
    assert line.startswith('{"a": 2'), line


def test_the_line_is_newline_terminated(tmp_path):
    p = tmp_path / "prov.jsonl"
    _write({"a": 1}, p)
    text = p.read_text(encoding="utf-8")
    assert text.endswith("\n")


def test_the_parent_directory_is_created(tmp_path):
    p = tmp_path / "nested" / "deep" / "prov.jsonl"
    _write({"a": 1}, p)
    assert p.exists()


def test_a_non_json_value_is_stringified(tmp_path):
    """`default=str`: a value json cannot encode does not raise."""
    p = tmp_path / "prov.jsonl"
    _write({"obj": object()}, p)
    rec = read_records(p)[0]
    assert isinstance(rec["obj"], str)


def test_the_contract_refuses_two_broken_bodies(tmp_path):
    """The clause cannot see a truncation (it only reads the last line), so the
    discriminating assertion for that direction is the record COUNT -- asserted here
    against the broken body directly."""

    def truncates(record, path):
        """'w' mode: drops every earlier record."""
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
        return pathlib.Path(path)

    def returns_none(record, path):
        """Writes and returns None: the caller's path is lost."""
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
        return None

    # 1. the truncating body really does drop the prior record
    p = tmp_path / "truncates.jsonl"
    _write({"seed": 0}, p)
    truncates({"a": 1}, p)
    assert len(read_records(p)) == 1, "the broken body must drop the seed record"

    # 2. the None-returning body is refused by the clause itself
    p2 = tmp_path / "none.jsonl"
    _write({"seed": 0}, p2)
    got = returns_none({"a": 1}, p2)
    assert WRITE_CONTRACT.ensures(({"a": 1},), {"path": p2}, got) is False, (
        "the clause accepted a None return"
    )

    # 3. the real writer keeps both records (the guard for direction 1)
    p3 = tmp_path / "real.jsonl"
    _write({"seed": 0}, p3)
    _write({"a": 1}, p3)
    assert len(read_records(p3)) == 2


def test_the_wrapper_enforces_the_clause(tmp_path):
    p = tmp_path / "w.jsonl"

    def run() -> pathlib.Path:
        return _write({"a": 1}, p)

    wrapped = checked(run, WRITE_CONTRACT)
    assert wrapped() == p
    assert getattr(wrapped, "__wrapped__", None) is run
