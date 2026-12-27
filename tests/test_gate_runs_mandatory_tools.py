"""The gate must actually run all four mandatory tools (THE RULE clause 20, ledger R141).

User instruction, 2026-12-19: "make it part of the rule — not only ruff but vulture, Serena and
repomap scans to be used in a mandatory behaviour".

Clause 20 makes all four mandatory on every change: **ruff**, **vulture**, **Serena** and
**repomap**. The failure mode this test closes is the one the clause was written against —
`gate.sh` ran ruff + vulture and called it "the gate", while Serena and repomap were only ever
used by hand, so "the gate passed" did not mean what the rule claims.

This is a source-level check on `scripts/gate.sh` because running the gate inside a test would
take minutes and spawn Node. It asserts the stages exist and are wired; it does not pretend to
prove the tools' output is correct.
"""

from __future__ import annotations

import pathlib

_REPO = pathlib.Path(__file__).resolve().parent.parent
_GATE = _REPO / "scripts" / "gate.sh"


def _gate() -> str:
    return _GATE.read_text(encoding="utf-8")


def test_the_gate_runs_ruff_check_and_format():
    """The original two stages (clauses 9-10) must still be there."""
    s = _gate()
    assert "ruff check" in s
    assert "ruff format --check" in s


def test_the_gate_runs_the_skill_review_in_the_same_pass():
    """Clause 10: ruff is never a review on its own."""
    assert "scripts/skill_review.py" in _gate()


def test_the_gate_runs_vulture():
    """Clause 20: vulture is mandatory, not optional."""
    s = _gate()
    assert "vulture" in s
    assert "--min-confidence 80" in s


def test_the_vulture_stage_can_actually_find_the_binary():
    """Ledger R229. `command -v vulture` was FALSE on the authoring machine — vulture is
    installed in `.venv`, which is not on PATH — so the stage printed "NOT INSTALLED" while
    the gate printed PASS, and a 100%-confidence unreachable `assert` went unreviewed for
    R1-R227. The stage must resolve the binary the way the ruff stages resolve `$PY`."""
    s = _gate()
    stage = s.split("=== 5/8 dead code", 1)[1].split("=== 6/8", 1)[0]
    assert "if command -v vulture" not in stage, (
        "gating the stage on `command -v` is the bug: it is false when vulture is in .venv, "
        "which makes the whole dead-code check silently skip while the gate still says PASS"
    )
    assert ".venv/bin/vulture" in s
    assert '[ -x "$_VT_BIN" ]' in s, "the stage must test the resolved path, not PATH"


def test_the_vulture_stage_excludes_machine_local_trees():
    """The other half of R229: vulture does not read `.gitignore`, so a whole-repo run
    walked `.venv/` (site-packages) and the archived `cache/kaggle/**` clones and reported
    ~15 findings that were copies of already-reviewed source."""
    s = _gate()
    stage = s.split("=== 5/8 dead code", 1)[1].split("=== 6/8", 1)[0]
    # Comment lines describe the flag; only a real command line passes it. Reading the
    # comment made this guard pass after the flag was deleted (checked in R229).
    live = "\n".join(ln for ln in stage.splitlines() if not ln.lstrip().startswith("#"))
    assert "--exclude" in live, "the vulture command must pass --exclude"
    exclude_arg = live.split("--exclude", 1)[1].split("\n", 1)[0]
    assert "*/.venv/*" in exclude_arg
    assert "cache" in exclude_arg


def test_the_gate_runs_repomap():
    """Clause 20: repomap impact must run in the gate pass."""
    s = _gate()
    assert "@sylphx/repomap" in s
    assert "impact --changed" in s


def test_the_gate_runs_serena():
    """Clause 20: Serena must run in the gate pass (headless health-check)."""
    s = _gate()
    assert "serena" in s
    assert "health-check" in s


def test_the_pass_line_names_every_mandatory_tool():
    """The PASS message must not under-claim: it is what a reader trusts."""
    line = next(row for row in _gate().splitlines() if "GATE: PASS" in row)
    for tool in ("ruff", "skill review", "vulture", "repomap", "Serena"):
        assert tool in line, f"GATE: PASS does not name {tool}"


def test_the_stages_are_numbered_consistently():
    """The old file mixed '1/4' with '5/6'; a stage count must be one number."""
    s = _gate()
    import re

    marks = re.findall(r"=== (\d+)/(\d+) ", s)
    assert marks, "no stage markers found"
    totals = {total for _, total in marks}
    assert len(totals) == 1, f"inconsistent stage totals: {sorted(totals)}"
    total = int(totals.pop())
    nums = sorted(int(n) for n, _ in marks)
    assert nums == list(range(1, total + 1)), f"stages not 1..{total}: {nums}"
