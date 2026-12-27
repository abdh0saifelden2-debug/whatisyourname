"""R271: thirty-seventh contract -- `jsonl_log.atomic_write_jsonl`, the atomic replace.

The docstring states the ordering and the reason:

    "Replace a JSONL file atomically, returning the count written.
     Writes to ``<path>.tmp``, flushes, ``fsync``s and only then ``os.replace``s, so a
     power loss leaves either the old file or the new one -- never a truncated mixture.
     The fsync-before-replace ordering is taken from the strictest existing caller (the
     prediction ledger)."

Measured: writing 2 records returns 2 and reads back; a second write REPLACES (1 record
-> the file has only that one); no `.tmp` is left behind; an empty iterable writes 0 and
an empty file; a generator is consumed and counted.

The clause pins the properties a caller depends on: the return value is the record
count, the file after the call holds exactly those records (a replace, not an append),
and no `.tmp` file survives. The discriminating case is **replace vs append**: a body
that opened the target in `"a"` mode would pass "reads back the records" but leave the
old ones in place.
"""

from __future__ import annotations

import pathlib

from operator1.contracts import Contract, checked
from operator1.jsonl_log import atomic_write_jsonl, read_jsonl


def _ensures_atomic(args, _kwargs, result) -> bool:
    if not isinstance(result, int):
        return False
    records = args[0]
    path = pathlib.Path(args[1])
    # 1. no .tmp sibling survives
    tmp = path.with_suffix(path.suffix + ".tmp")
    if tmp.exists():
        return False
    # 2. the file holds exactly `result` records
    if not path.exists():
        return result == 0
    got = read_jsonl(path)
    if len(got) != result:
        return False
    # 3. when the input was a sequence, the records are the ones written
    if isinstance(records, list):
        return got == records
    return True


ATOMIC_CONTRACT = Contract(
    name="atomic_write_jsonl",
    requires=None,
    ensures=_ensures_atomic,
    cases=(),  # driven by tmp-file tests: a Contract case cannot carry a path
)


def test_the_atomic_contract_holds(tmp_path):
    p = tmp_path / "log.jsonl"
    records = [{"a": 1}, {"b": 2}]
    n = atomic_write_jsonl(records, p)
    assert ATOMIC_CONTRACT.ensures((records, p), {}, n)
    assert n == 2


def test_the_return_value_is_the_record_count(tmp_path):
    p = tmp_path / "log.jsonl"
    assert atomic_write_jsonl([{"a": 1}, {"b": 2}, {"c": 3}], p) == 3
    assert atomic_write_jsonl([], p) == 0
    assert atomic_write_jsonl(({"i": i} for i in range(4)), p) == 4


def test_a_second_write_replaces_rather_than_appends(tmp_path):
    """The discriminating case: an append body leaves the old records behind."""
    p = tmp_path / "log.jsonl"
    atomic_write_jsonl([{"a": 1}, {"b": 2}], p)
    atomic_write_jsonl([{"c": 3}], p)
    assert read_jsonl(p) == [{"c": 3}], "the file was appended to, not replaced"


def test_no_tmp_file_survives(tmp_path):
    p = tmp_path / "log.jsonl"
    atomic_write_jsonl([{"a": 1}], p)
    leftovers = list(tmp_path.glob("*.tmp"))
    assert leftovers == [], leftovers


def test_an_empty_iterable_writes_an_empty_file(tmp_path):
    p = tmp_path / "log.jsonl"
    assert atomic_write_jsonl([], p) == 0
    assert read_jsonl(p) == []


def test_the_parent_directory_is_created(tmp_path):
    p = tmp_path / "nested" / "deeper" / "log.jsonl"
    assert atomic_write_jsonl([{"a": 1}], p) == 1
    assert read_jsonl(p) == [{"a": 1}]


def test_strict_mode_scrubs_non_finite_floats(tmp_path):
    """`strict=True` passes each record through json_safe before writing."""
    p = tmp_path / "log.jsonl"
    atomic_write_jsonl([{"v": float("nan")}], p, strict=True)
    text = p.read_text(encoding="utf-8")
    assert "NaN" not in text and "null" in text, text


def test_the_contract_refuses_two_broken_bodies(tmp_path):
    def appends_instead_of_replacing(records, path, strict=False):
        """Opens the target in append mode: old records survive."""
        import json

        target = pathlib.Path(path)
        n = 0
        with open(target, "a", encoding="utf-8") as handle:
            for record in records or []:
                handle.write(json.dumps(record, default=str) + "\n")
                n += 1
        return n

    def returns_the_wrong_count(records, path, strict=False):
        """Counts one more than written."""
        return atomic_write_jsonl(records, path, strict=strict) + 1

    # the append body really does leave the old records
    p1 = tmp_path / "append.jsonl"
    appends_instead_of_replacing([{"a": 1}], p1)
    appends_instead_of_replacing([{"c": 3}], p1)
    assert read_jsonl(p1) == [{"a": 1}, {"c": 3}], "the broken body must append"
    assert ATOMIC_CONTRACT.ensures(([{"c": 3}], p1), {}, 1) is False

    # the wrong-count body is refused by the count check
    p2 = tmp_path / "count.jsonl"
    bad = returns_the_wrong_count([{"a": 1}], p2)
    assert bad == 2
    assert ATOMIC_CONTRACT.ensures(([{"a": 1}], p2), {}, bad) is False

    # and the real function is right on both
    assert atomic_write_jsonl([{"a": 1}], p2) == 1


def test_the_wrapper_enforces_the_clause(tmp_path):
    p = tmp_path / "w.jsonl"
    wrapped = checked(atomic_write_jsonl, ATOMIC_CONTRACT)
    assert wrapped([{"a": 1}], p) == 1
    assert getattr(wrapped, "__wrapped__", None) is atomic_write_jsonl
