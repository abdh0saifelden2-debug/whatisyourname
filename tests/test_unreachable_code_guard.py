"""No statement may follow an unconditional `while True` that never breaks (ledger R228).

vulture reported `operator1/models/monte_carlo.py:2714` at 100% confidence::

    while True:
        ...
        return ...          # two returns, no break
    assert best is not None  # unreachable, but keeps the type checker honest

The assert really was unreachable: the loop's only exits are the two `return`s inside it,
so nothing after the loop can execute. vulture was right, and it had been right since the
function was written — the finding survived 227 ledger rows because **the gate's vulture
stage never ran** (see ledger R229): `command -v vulture` fails, vulture lives in `.venv`,
and the stage printed "NOT INSTALLED - skipped" while the gate still reported PASS.

Where the assertion was wrong is not "unreachable" — it is that it was the WRONG FIX for
the real problem. Ledger R114 kept it because deleting it *alone* made `best` an unused
variable (vulture 60%). But `best = result` was itself a dead store in a loop whose every
iteration either returns or is superseded by the next one's `run_monte_carlo` result, and a
type checker does not need it either: `mypy operator1/models/monte_carlo.py` reports
**12** errors for the file with the assert present and **12** without (measured in R228 by
restoring the pair, running mypy, and restoring the deletion), and this repo configures no
type checker anyway. So the pair (dead store + unreachable assert) is removed together.

This guard is the mechanical form of the rule: **a statement after a `while True` with no
`break` in it is unreachable code, and unreachable code is a defect regardless of the
comment that justifies it.** Scope is stated honestly: it walks `while True` / `while 1`
literals at statement level only, so it will not see a `while flag:` whose flag is never
reassigned, and it does not look inside `try`/`finally` chains. It is a parse-level check
over every tracked Python file, not a semantic read.
"""

from __future__ import annotations

import ast
import pathlib

_REPO = pathlib.Path(__file__).resolve().parent.parent
# Machine-local and vendored trees are not source. `.gitignore` names `cache/`, so the
# archived `cache/kaggle/**` clones are skipped as a PREFIX (not by the name "cache",
# which would also drop a legitimate `operator1/steps/cache_*.py`).
_SKIP_PARTS = {".venv", "__pycache__", "node_modules", ".git", ".pytest_cache"}
_SKIP_PREFIXES = ("cache",)


def _skip(rel: pathlib.PurePath) -> bool:
    parts = rel.parts
    if _SKIP_PARTS & set(parts):
        return True
    return bool(parts) and parts[0] in _SKIP_PREFIXES


def _is_while_true(node: ast.While) -> bool:
    """`while True` -- and `while 1`, which means the same thing."""
    test = node.test
    if isinstance(test, ast.Constant):
        return test.value is True or test.value == 1
    return False


def _has_break(node: ast.While) -> bool:
    """A `break` in this loop's own body ends it. A `break` inside an inner loop does not,
    but treating it as one only makes the check quieter, never wrong about what it
    reports: every hit it does report has no break anywhere in the loop."""
    return any(isinstance(n, ast.Break) for n in ast.walk(node))


def _source_files() -> list[pathlib.Path]:
    out = []
    for path in _REPO.rglob("*.py"):
        if _skip(path.relative_to(_REPO)):
            continue
        out.append(path)
    return out


def _offenders() -> list[tuple[str, int, int]]:
    """(file, while-line, first-dead-statement-line) for every unreachable tail found."""
    hits: list[tuple[str, int, int]] = []
    for path in _source_files():
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            # INTENTIONAL: a file that does not parse cannot contribute a finding here, and
            # failing to compile it is already a different check's subject (gate stage 3/8
            # runs py_compile over the tree). Skipping it keeps one unparseable file from
            # hiding the other 500 behind it.
            continue
        for scope in ast.walk(tree):
            body = getattr(scope, "body", None)
            if not isinstance(body, list):
                continue
            for i, stmt in enumerate(body):
                if isinstance(stmt, ast.While) and _is_while_true(stmt):
                    if _has_break(stmt):
                        continue
                    if i + 1 < len(body):
                        hits.append(
                            (
                                str(path.relative_to(_REPO)),
                                stmt.lineno,
                                body[i + 1].lineno,
                            )
                        )
    return hits


def test_the_scanner_finds_python_files_to_check():
    """Guard the guard: an empty file list would make the assertion below vacuous."""
    files = _source_files()
    assert len(files) > 200, f"scanner saw only {len(files)} files - the walk is broken"


def test_adaptive_monte_carlo_is_the_shape_this_guard_was_written_for():
    """The R228 site must still parse as 'while True, returns only, nothing after it'."""
    path = _REPO / "operator1" / "models" / "monte_carlo.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    fn = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name == "run_monte_carlo_adaptive"
    )
    loops = [s for s in ast.walk(fn) if isinstance(s, ast.While) and _is_while_true(s)]
    assert len(loops) == 1, "the adaptive driver no longer has exactly one while True"
    loop = loops[0]
    assert _has_break(loop) is False, "the loop gained a break - re-read this guard's premise"
    # The two documented exits are still inside the loop.
    returns = [n for n in ast.walk(loop) if isinstance(n, ast.Return)]
    assert len(returns) == 2, f"expected the converged / max_paths returns, found {len(returns)}"
    # And the assert+dead-store pair is gone for good.
    src = path.read_text(encoding="utf-8")
    assert "best is not None" not in src.split("def run_monte_carlo_adaptive")[1]


def test_no_statement_follows_an_unconditional_while_true():
    """The repo-wide rule. A hit here is unreachable code, whatever the comment says."""
    hits = _offenders()
    assert hits == [], "unreachable statement(s) after `while True` with no break: " + ", ".join(
        f"{f}:{w} (dead at {d})" for f, w, d in hits
    )
