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
