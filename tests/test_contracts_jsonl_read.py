"""R246: thirteenth contract -- the JSONL reader, where the rule is what it REFUSES.

`read_jsonl`'s docstring is an explicit contract about torn writes:

    "Read every record, skipping a torn final line. A crash mid-append can leave a
     partial line. Skipping just that line matters because the alternative -- aborting
     the read -- would lose every record before it, and these files are append-only so
     nothing rewrites them."

So the rule has two halves that pull against each other:

* a torn/unparseable line is **skipped and the rest kept** (a read must never abort), and
* a line that is not a JSON object (`[1,2]`, `"text"`, `7`) is also skipped, though a
  valid object is always returned.

That combination is what a wrong body breaks: `json.loads` on the whole file, or a
`raise` on the first bad line, both satisfy "returns objects" and both lose data. The
falsification rebuilds each.
"""

from __future__ import annotations

import json
import pathlib

from operator1.contracts import Contract, checked
from operator1.jsonl_log import read_jsonl

# Payload text (not paths): the clause is about parsing, and the caller writes the file.
_GOOD = [{"a": 1}, {"b": "two"}]


def _write(tmp_path: pathlib.Path, text: str) -> pathlib.Path:
    p = tmp_path / "log.jsonl"
    p.write_text(text, encoding="utf-8")
    return p


def _ensures_read(_args, _kwargs, result) -> bool:
    """Every returned item must be a dict parsed from a well-formed object line."""
    if not isinstance(result, list):
        return False
    return all(isinstance(r, dict) for r in result)


READ_CONTRACT = Contract(
    name="read_jsonl",
    requires=None,
    ensures=_ensures_read,
    cases=(),  # driven by the tmp-file tests below: a Contract case cannot carry a path
)


def test_the_read_contract_holds_on_a_tmp_file(tmp_path):
    p = _write(tmp_path, "\n".join(json.dumps(r) for r in _GOOD) + "\n")
    got = read_jsonl(p)
    assert READ_CONTRACT.ensures((p,), {}, got)
    assert got == _GOOD


def test_a_torn_final_line_is_skipped_and_the_rest_kept(tmp_path):
    """The rule. A crash mid-append leaves `{"a": 1` and the earlier records must survive."""
    p = _write(tmp_path, '{"a": 1}\n{"b": 2}\n{"torn": ')
    assert read_jsonl(p) == [{"a": 1}, {"b": 2}]


def test_a_torn_middle_line_does_not_abort_the_read(tmp_path):
    """Same rule even when the bad line is not last."""
    p = _write(tmp_path, '{"a": 1}\n{oops}\n{"c": 3}\n')
    assert read_jsonl(p) == [{"a": 1}, {"c": 3}]


def test_blank_lines_are_ignored(tmp_path):
    p = _write(tmp_path, '{"a": 1}\n\n\n{"b": 2}\n')
    assert read_jsonl(p) == [{"a": 1}, {"b": 2}]


def test_a_non_object_line_is_skipped(tmp_path):
    """A JSON array or scalar is not a record: the file is a list of objects."""
    p = _write(tmp_path, '[1, 2]\n{"a": 1}\n"text"\n7\n{"b": 2}\n')
    assert read_jsonl(p) == [{"a": 1}, {"b": 2}]


def test_a_missing_file_reads_as_empty(tmp_path):
    assert read_jsonl(tmp_path / "nope.jsonl") == []


def test_an_empty_file_reads_as_empty(tmp_path):
    assert read_jsonl(_write(tmp_path, "")) == []


def test_the_contract_refuses_two_broken_bodies(tmp_path):
    """Each broken body gets a file that EXPOSES its defect (first attempt gave the
    scalar-returning body a file with no scalar line, so it looked correct)."""

    def aborts_on_the_first_bad_line(path) -> list:
        """The pre-fix shape: one torn line loses every record after it."""
        out = []
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                out.append(json.loads(line))  # raises on the torn line
        return out

    def returns_every_line_including_scalars(path) -> list:
        """Satisfies "no crash" while returning a non-record: `json.loads` of `[1,2]`."""
        out = []
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    # INTENTIONAL: this IS the broken body -- it swallows the torn line
                    # to satisfy "no crash" while returning a non-dict record.
                    continue
        return out

    torn = _write(tmp_path, '{"a": 1}\n{torn\n{"c": 3}\n')
    with_scalar = tmp_path / "scalar.jsonl"
    with_scalar.write_text('[1, 2]\n{"a": 1}\n"text"\n', encoding="utf-8")

    # 1. the aborting body refuses itself by raising
    try:
        aborts_on_the_first_bad_line(torn)
    except json.JSONDecodeError:
        # INTENTIONAL: the broken body must raise on the torn line; catching it here is
        # the assertion that it did.
        pass
    else:
        raise AssertionError("the aborting body must raise on the torn line to be a defect")

    # 2. the scalar-returning body returns a valid-looking list that `ensures` must refuse
    got = returns_every_line_including_scalars(with_scalar)
    assert got == [[1, 2], {"a": 1}, "text"], got
    assert READ_CONTRACT.ensures((with_scalar,), {}, got) is False, (
        "the clause accepted a non-dict record"
    )

    # ...and the real implementation answers that same file correctly.
    assert read_jsonl(with_scalar) == [{"a": 1}]


def test_a_broken_body_that_returns_a_scalar_is_refused(tmp_path):
    """The discriminating case on its own: `ensures` must reject a non-dict record."""
    assert READ_CONTRACT.ensures((tmp_path,), {}, [{"ok": True}]) is True
    assert READ_CONTRACT.ensures((tmp_path,), {}, [[1, 2]]) is False
    assert READ_CONTRACT.ensures((tmp_path,), {}, ["text"]) is False


def test_the_wrapper_enforces_the_clause(tmp_path):
    p = _write(tmp_path, '{"a": 1}\n{x}\n{"b": 2}\n')
    wrapped = checked(read_jsonl, READ_CONTRACT)
    assert wrapped(p) == [{"a": 1}, {"b": 2}]
    assert getattr(wrapped, "__wrapped__", None) is read_jsonl
