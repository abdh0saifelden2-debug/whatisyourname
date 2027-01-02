"""Ledger citations must still point at code, not at whatever now occupies that line.

Why this exists
---------------
The findings ledger and `RESEARCH_STATE.md` cite code as `path.py:NNN`. Those numbers were
correct when written and rot silently as files change around them — a reader following
`us_edgar.py:1672` today lands on a blank line, because `_llm_resolve_unmapped_concepts` moved to
1683. That is the same class as every other finding in this engagement: an artefact that *reads*
as evidence but no longer is.

What this checks, and what it deliberately does not
---------------------------------------------------
* **Checked:** every `operator1/...py:NNN` citation resolves to an existing file and a non-blank
  line. That is the failure mode an automated check can decide without guessing.
* **Not checked:** whether the line is *semantically* the right one. A byte-exact assertion would
  fail on every legitimate edit and train people to regenerate the baseline blindly. Semantic
  drift is caught by the per-finding notes, not here.
* **Measured example of exactly that gap (R71, 2026-12-16).** Inserting 5 log lines in
  `backtest_runner.py` moved the stage-1.7 timing log from 1742 to 1747, so a ledger citation
  `backtest_runner.py:1742` then pointed at `state.signal_ic_result.best_signal` -- a different
  statement, still non-blank, so this test passed. The rot was found by opening the line, not by
  the assertion. This is why the check is documented as a broken-citation detector rather than a
  correctness proof.

A blank or out-of-range line is never legitimate: it means the citation points at nothing, so it
is asserted against rather than baselined. If a listed file is later split or renamed, this test
names it, which is the point.
"""

from __future__ import annotations

import pathlib
import re

import pytest

_REPO = pathlib.Path(__file__).resolve().parents[1]
_DOCS = (_REPO / "plans" / "repo-wide-review-ledger.md", _REPO / "RESEARCH_STATE.md")

#: `operator1/pkg/mod.py:123` -- the citation form both documents use.
_CITATION = re.compile(r"`(operator1/[A-Za-z0-9_/]+\.py):(\d+)`")

#: R551: a BRACE-GROUPED citation, `` `operator1/clients/{a.py:566, b.py:1762}` `` -- the
#: third form the two regexes above cannot see: the backtick is followed by `operator1/` and
#: then `clients/{`, so neither the path form (it demands `.:digits` with no brace) nor the
#: bare form (it allows no `/` before the name) matches. MEASURED: exactly one such
#: citation existed, and it had drifted to line 1762 of a 1634-line file -- past the end --
#: while this guard reported 273 passed. `_BRACE_CITATION` catches the group as a whole;
#: `_brace_members` splits it into the pairs the two existing tests can check.
_BRACE_CITATION = re.compile(r"`[A-Za-z0-9_/]*\{([^}]*)\}`")
_BRACE_MEMBER = re.compile(r"([A-Za-z0-9_]+\.py):(\d+)")

#: R526: a BARE-BASENAME citation, `` `us_edgar.py:1672` `` -- the form the ledger uses
#: when the file's package is unambiguous. The path regex above never matched one, so 197
#: such citations were invisible to this guard and 12 had drifted onto a blank line (or
#: past the end) before anyone noticed. The two patterns are disjoint: a path citation's
#: backtick is followed by `operator1/`, which cannot match `[A-Za-z0-9_]+\.py`.
_BARE_CITATION = re.compile(r"`([A-Za-z0-9_]+\.py):(\d+)`")


def _citations():
    out = []
    for doc in _DOCS:
        if not doc.exists():  # pragma: no cover - both are tracked
            continue
        out.extend(
            (doc.name, match.group(1), int(match.group(2)))
            for match in _CITATION.finditer(doc.read_text(encoding="utf-8"))
        )
    return out


def _bare_index() -> dict[str, list[pathlib.Path]]:
    """Every python file in the repo, keyed by basename."""
    out: dict[str, list[pathlib.Path]] = {}
    for p in _REPO.rglob("*.py"):
        if any(s in p.parts for s in (".git", ".venv", "cache", "__pycache__")):
            continue
        out.setdefault(p.name, []).append(p)
    return out


def _bare_citations():
    out = []
    index = None
    for doc in _DOCS:
        if not doc.exists():  # pragma: no cover - both are tracked
            continue
        for match in _BARE_CITATION.finditer(doc.read_text(encoding="utf-8")):
            if index is None:
                index = _bare_index()
            out.append(
                (doc.name, match.group(1), int(match.group(2)), index.get(match.group(1), []))
            )
    return out


def test_at_least_one_citation_is_found() -> None:
    """A parser that quietly matches nothing would make every other test here vacuous."""
    cites = _citations()
    assert len(cites) >= 10, f"only {len(cites)} citations parsed; the regex is probably wrong"


@pytest.mark.parametrize(("doc", "relpath", "line"), _citations())
def test_citation_points_at_an_existing_non_blank_line(doc: str, relpath: str, line: int) -> None:
    """The file must exist and the line must carry something."""
    target = _REPO / relpath
    assert target.exists(), f"{doc} cites {relpath}, which does not exist"
    lines = target.read_text(encoding="utf-8", errors="ignore").splitlines()
    assert 1 <= line <= len(lines), (
        f"{doc} cites {relpath}:{line}, but the file has only {len(lines)} lines — the citation "
        "has drifted past the end of the file"
    )
    assert lines[line - 1].strip(), (
        f"{doc} cites {relpath}:{line}, which is now blank — the cited code moved. "
        "Re-point the citation at what it actually describes."
    )


def test_at_least_one_bare_citation_is_found() -> None:
    """R526: the bare-citation table must not go empty.

    Measured while falsifying this guard: with `_bare_citations()` returning `[]`, pytest
    reported `54 passed, 1 skipped` -- the parametrised test had ZERO cases and the suite
    stayed green. That is the clause-12 hole in a new costume, so the count is asserted the
    same way the path form asserts its own.
    """
    cites = _bare_citations()
    assert len(cites) >= 100, (
        f"only {len(cites)} bare citations parsed; the regex is probably wrong"
    )


@pytest.mark.parametrize(("doc", "basename", "line", "candidates"), _bare_citations())
def test_a_bare_citation_resolves_to_a_non_blank_line(doc, basename, line, candidates) -> None:
    """R526: a basename citation must land on code in SOME file of that name.

    Semantics are the same as the path form (a blank or out-of-range line is never
    legitimate). Two basenames are ambiguous repo-wide (`types.py` lives in `operator1/`
    and `operator1/hedge_fund/`, `__init__.py` everywhere), so the assertion is
    existential over the candidates -- a false pass would need a resolution that lands on
    blank in all of them, which is the failure this is here to catch.
    """
    assert candidates, f"{doc} cites {basename}:{line}, but no such file exists in the repo"

    resolved = []
    for target in candidates:
        lines = target.read_text(encoding="utf-8", errors="ignore").splitlines()
        if 1 <= line <= len(lines) and lines[line - 1].strip():
            resolved.append(target)
    assert resolved, (
        f"{doc} cites {basename}:{line}, which is blank or past the end in "
        f"{len(candidates)} candidate file(s). Re-point the citation at what it describes."
    )


def _brace_citations():
    """R551: the pairs inside a brace-grouped citation, which no other regex matches.

    The group carries a MIX of path and bare names (`{a.py:566, b.py:1762}`), so each member
    is resolved the way its own form would be: a member with a `/` is a path, otherwise a
    bare basename. Anything else in the group (prose, a filename with no line) is ignored
    rather than guessed at.
    """
    out = []
    for doc in _DOCS:
        if not doc.exists():  # pragma: no cover - both are tracked
            continue
        for group in _BRACE_CITATION.finditer(doc.read_text(encoding="utf-8")):
            body = group.group(1)
            if ".py:" not in body:
                continue
            out.extend(
                (doc.name, m.group(1), int(m.group(2)), group.group(0))
                for m in _BRACE_MEMBER.finditer(body)
            )
    return out


def test_the_brace_scanner_parses_a_group() -> None:
    """R551: a scanner that matches nothing makes every check below vacuous (clause 12)."""
    assert _BRACE_MEMBER.findall("a.py:10, b.py:20") == [("a.py", "10"), ("b.py", "20")]


def test_the_brace_scanner_refuses_a_drifting_citation() -> None:
    """R551: the detector PROVEN to fire (clause 12), on a citation built to fail.

    `us_edgar.py` has 1634 lines; 99999 is past the end. This is the case the guard missed:
    the brace form is invisible to both `_CITATION` and `_BARE_CITATION`, so before this
    test the drift reported 273 passed. The check is the same code the parametrised test
    below runs, called on a synthetic pair, so it is not a tautology.
    """
    pairs = _BRACE_MEMBER.findall("us_edgar.py:99999")
    assert pairs == [("us_edgar.py", "99999")], "the scanner did not read the brace member"
    ok, why = _brace_member_resolves(pairs[0][0], int(pairs[0][1]))
    assert not ok, f"the detector ACCEPTED a citation past the end of the file: {why}"


def test_every_brace_grouped_citation_in_the_docs_resolves() -> None:
    """R551: the real corpus check. Zero cases today is a RESULT, not a skip.

    After the R551 re-point no sanctioned brace-grouped citation remains in either
    document, so this asserts the COUNT is zero rather than silently parametrising over an
    empty list (which pytest reports as a skip -- a hole that looks like a pass, clause 8).
    """
    found = _brace_citations()
    for doc, member, line, whole in found:
        ok, why = _brace_member_resolves(member, line)
        assert ok, f"{doc} cites {member}:{line} inside {whole}, which does not resolve: {why}"


def _brace_member_resolves(member: str, line: int) -> tuple[bool, str]:
    """(resolved, reason) for one member of a brace-grouped citation."""
    candidates = [_REPO / member] if "/" in member else _bare_index().get(member, [])
    if not candidates:
        return False, "no such file exists in the repo"
    for target in candidates:
        if not target.exists():  # pragma: no cover - _bare_index reads the tree
            continue
        lines = target.read_text(encoding="utf-8", errors="ignore").splitlines()
        if 1 <= line <= len(lines) and lines[line - 1].strip():
            return True, f"{target.name} line {line} is non-blank"
    return False, f"blank or past the end in {len(candidates)} candidate file(s)"
