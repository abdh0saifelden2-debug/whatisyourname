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
