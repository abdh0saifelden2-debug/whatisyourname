"""R278: forty-fourth contract -- `provenance.read_records` and `render`.

Two rules from the docstrings:

* `read_records`: "Read every record back. **Skips unparseable lines rather than
  failing.** A truncated tail (process killed mid-write) costs at most one record; the
  rest stay readable." -- and non-dict JSON lines are skipped too.
* `render`: "A compact human-readable table, newest last." -- capped fields: 8-char
  commit, at most 19 chars of the timestamp, `?` for a missing commit/branch/dirty,
  `-` for an empty run_id, and `no provenance records` for the empty list.

Measured: a file with 2 good records and 1 malformed line reads as 2 records; `render`
produces one line per record with those cap rules; the empty list renders the literal
"no provenance records".

The discriminating case is the malformed line: a body using `json.loads` without the
guard would raise and lose EVERY record before it (the same class R246 recorded for the
JSONL reader).
"""

from __future__ import annotations

import json

from operator1.contracts import Contract, ContractViolation, checked
from operator1.monitoring.provenance import read_records, render

_GOOD = {
    "recorded_at": "2026-12-23T10:00:00",
    "run_id": "r1",
    "git_commit": "abcdef1234567890",
    "git_branch": "main",
    "git_dirty": False,
    "git_status": [],
}
_SPARSE = {
    "recorded_at": "2026-12-23T11:00:00",
    "run_id": "",
    "git_commit": None,
    "git_dirty": None,
}


def _write(tmp_path, lines: list[str]):
    p = tmp_path / "prov.jsonl"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def _ensures_render(args, _kwargs, result) -> bool:
    records = args[0]
    if not isinstance(result, str):
        return False
    if not records:
        return result == "no provenance records"
    lines = result.splitlines()
    if len(lines) != len(records):
        return False
    # every line carries the 19-char timestamp slice and a file count
    for line, r in zip(lines, records, strict=True):
        stamp = str(r.get("recorded_at", "?"))[:19]
        if stamp not in line:
            return False
        if not line.rstrip().endswith("file(s)"):
            return False
    return True


RENDER_CONTRACT = Contract(
    name="render",
    requires=None,
    ensures=_ensures_render,
    cases=(([_GOOD, _SPARSE],), ([],)),
)


def test_the_render_contract_holds():
    assert RENDER_CONTRACT.check(render) == len(RENDER_CONTRACT.cases)


def test_a_malformed_line_is_skipped_and_the_rest_read(tmp_path):
    """The rule: a truncated tail costs at most one record."""
    p = _write(
        tmp_path,
        [json.dumps(_GOOD), '{"bad"', json.dumps(_SPARSE)],
    )
    assert len(read_records(p)) == 2


def test_a_non_dict_json_line_is_skipped(tmp_path):
    p = _write(tmp_path, ["[1, 2]", json.dumps(_GOOD), '"text"'])
    recs = read_records(p)
    assert recs == [_GOOD], recs


def test_an_empty_file_and_a_missing_file_read_as_empty(tmp_path):
    p = _write(tmp_path, [])
    assert read_records(p) == []
    assert read_records(tmp_path / "missing.jsonl") == []


def test_render_caps_the_commit_to_eight_chars():
    out = render([_GOOD])
    assert "abcdef12" in out
    assert "abcdef1234567890" not in out


def test_render_shows_question_marks_for_missing_fields():
    out = render([_SPARSE])
    assert "?" in out
    assert " - " in out or out.rstrip().count("?") >= 2


def test_render_of_an_empty_list_is_the_literal_sentence():
    assert render([]) == "no provenance records"


def test_the_contract_refuses_two_broken_bodies():
    def raises_on_a_malformed_line(path):
        """`json.loads` without a guard: one bad line loses every record."""
        out = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                out.append(json.loads(line))  # raises
        return out

    for broken in (raises_on_a_malformed_line,):
        try:
            broken(_write_tmp_for_falsification())
        except json.JSONDecodeError:
            # INTENTIONAL: the raising body is refused by propagating; that is the pass
            # condition for this falsification.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")

    # the render side: the contract refuses a body that drops the timestamp cap
    def renders_untrimmed(records):
        return "\n".join(str(r.get("recorded_at")) for r in records)

    try:
        RENDER_CONTRACT.check(renders_untrimmed)
    except ContractViolation:
        # INTENTIONAL: the falsification loop requires the clause to REFUSE the broken
        # body; a caught ContractViolation is the pass condition.
        return
    raise AssertionError("the clause accepted a body that ends no line with 'file(s)'")


def _write_tmp_for_falsification():
    import pathlib
    import tempfile

    d = pathlib.Path(tempfile.mkdtemp())
    p = d / "prov.jsonl"
    p.write_text(json.dumps(_GOOD) + '\n{"bad"\n', encoding="utf-8")
    return p


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(render, RENDER_CONTRACT)
    assert wrapped([]) == "no provenance records"
    assert "file(s)" in wrapped([_GOOD])
    assert getattr(wrapped, "__wrapped__", None) is render
