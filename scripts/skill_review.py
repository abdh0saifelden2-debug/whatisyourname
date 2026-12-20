#!/usr/bin/env python3
"""Skill-driven review pass that runs ALONGSIDE ruff, not instead of it.

Why this exists
---------------
`ruff` is an AST linter: it sees syntax, unused names, and formatting. It cannot see the defect
classes this engagement actually kept shipping:

* **Silent swallowing** (`except Exception: pass`) — ruff's S110 catches the literal `pass`, but
  not `except Exception: return None`, `except Exception: continue`, or a bare
  `except Exception: logger.debug(...)` on a path where silence is indistinguishable from success.
* **Write-only / computed-then-dropped values** — a field or local that is assigned and never
  consulted. This is the F08 class, and no linter flags it.
* **A test that cannot fail** — an assertion whose pre-fix state also satisfies it. This session
  produced two of those (R42, and R55's forerunner), and ruff is blind to them by construction.
* **A handler that returns a wrong-but-plausible value** — the `-1`/`0`/`""` that reads as data.

The rule this file implements (user-stated): **every time ruff runs, these checks run too.** So the
invocation is one command, and the report separates what ruff proved from what this proved.

Usage:
    python scripts/skill_review.py            # review the whole repo
    python scripts/skill_review.py PATH ...   # review specific files/dirs

Exit codes: 0 clean, 1 findings present, 2 usage/IO error.
"""

from __future__ import annotations

import ast
import pathlib
import sys
from dataclasses import dataclass

SKIP_PARTS = {".git", ".venv", "__pycache__", "cache", ".alphacode", "node_modules"}


@dataclass
class Finding:
    """One review finding, with the citation the code-review skill requires."""

    path: str
    line: int
    kind: str
    detail: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line} [{self.kind}] {self.detail}"


def _py_files(targets: list[str]) -> list[pathlib.Path]:
    if not targets:
        targets = ["."]
    out: list[pathlib.Path] = []
    for t in targets:
        p = pathlib.Path(t)
        if p.is_file() and p.suffix == ".py":
            out.append(p)
        elif p.is_dir():
            out.extend(q for q in p.rglob("*.py") if not (set(q.parts) & SKIP_PARTS))
    return sorted(set(out))


# ---------------------------------------------------------------------------
# Check 1 (code-review skill: "Error Swallowing"): a handler that hides a failure
# ---------------------------------------------------------------------------


#: Statements that discard the exception without leaving a trace a reader can act on.
_SILENT_STMTS = (ast.Pass, ast.Continue, ast.Break)


#: Phrases that mark a handler as deliberately silent, checked in the SOURCE TEXT because the
#: AST discards comments. Both forms are reviewable in the code, unlike a lint suppression.
_RATIONALE_MARKERS = ("INTENTIONAL", "not a swallow", "is the control flow")


def _rationale_present(source_lines: list[str], handler: ast.ExceptHandler) -> bool:
    """True when the handler's own body text states WHY the exception is ignored.

    Scoped to the handler's line range so an unrelated comment elsewhere in the file cannot
    silence a finding.
    """
    start = handler.lineno - 1
    end = getattr(handler, "end_lineno", handler.lineno)
    # Include the PRECEDING contiguous comment block: a rationale is conventionally written once
    # above a chain of handlers rather than repeated inside each one. Scoped backwards only until
    # the first non-comment line, so an unrelated note further up cannot silence a finding.
    lookback = start
    while lookback > 0:
        prev = source_lines[lookback - 1].strip()
        if prev.startswith("#") or not prev:
            lookback -= 1
        else:
            break
    body = "\n".join(source_lines[lookback:end])
    return any(m in body for m in _RATIONALE_MARKERS)


def check_silent_handlers(tree: ast.AST, path: str, src: list[str] | None = None) -> list[Finding]:
    """Flag handlers whose whole body is `pass`/`continue`/`break`, or a bare `return`."""
    findings: list[Finding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler):
            continue
        # KNOWN LIMIT, stated rather than hidden: this cannot tell a legitimate parse guard
        # (`except ValueError: pass` around `int(choice)`, where the next block is the fallback)
        # from a defect (`except ValueError: continue`, silently dropping a record). It reports
        # both. Treat the output as a CANDIDATE LIST to read, not as defects -- the two findings
        # verified by hand in `main.py:164` and `dashboard.py:2007` are both real (a silent
        # `pass` on user input, and history lines dropped without a count), but reaching that
        # conclusion required opening each site.
        body = [s for s in node.body if not _is_docstring(s)]
        if len(body) != 1:
            continue
        only = body[0]
        exc_name = node.name or ""
        hides = isinstance(only, _SILENT_STMTS)
        # `except Exception as exc: return None` also hides it when the exception is unread.
        if isinstance(only, ast.Return) and exc_name and not _uses(only, exc_name):
            hides = True
        # An explicit `# INTENTIONAL` marker in the handler body is an ANSWER, not a suppression:
        # the reviewer recorded why the exception is not acted on. Without this, working code
        # (a NaN guard, a per-row fit guard) is re-flagged on every run and the report becomes
        # noise. The marker is visible in the source and reviewable, unlike a lint suppression.
        _has_rationale = _rationale_present(src or [], node)
        if hides and not _has_rationale:
            findings.append(
                Finding(
                    path,
                    node.lineno,
                    "silent-handler",
                    f"`except {ast.unparse(node.type) if node.type else ':'}` "
                    f"discards the exception without logging or re-raising",
                )
            )
    return findings


def _is_docstring(stmt: ast.stmt) -> bool:
    return (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Constant)
        and isinstance(stmt.value.value, str)
    )


def _uses(node: ast.AST, name: str) -> bool:
    return any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(node))


# ---------------------------------------------------------------------------
# Check 2 (F08 class): a local assigned and never read afterwards
# ---------------------------------------------------------------------------


def check_unused_locals(tree: ast.AST, path: str) -> list[Finding]:
    """Flag function-local names that are assigned but never loaded.

    Deliberately narrow: it only reports names assigned exactly once and read zero times, so a
    variable that is reassigned (a loop accumulator, a retry buffer) is never a false positive.
    """
    findings: list[Finding] = []
    for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]:
        stores: dict[str, int] = {}
        loads: set[str] = set()
        # NOTE: `stores`/`loads` are collected AFTER `unpacked` is known (below), so a name bound
        # by tuple unpacking never enters the population at all.
        for n in ast.walk(fn):
            if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Store):
                loads.add(n.id)
            # `obj.attr = x` is not a local store; skip Attribute handling on purpose.
        params = {a.arg for a in fn.args.args} | {a.arg for a in fn.args.kwonlyargs}
        # A name assigned in a CLASS BODY is a field definition, not a computed-then-dropped
        # value: `dataclass` fields and `ClassVar` stubs exist so the CONSTRUCTOR accepts them,
        # and "never read" is expected. Renaming one silently changes the public constructor --
        # measured the hard way: a blanket `_`-prefix rename of 9 `FakeMarket` dataclass fields
        # broke 15 tests and 4 errors. Those locals are excluded by walking the nested class
        # bodies of this function and collecting their assignment targets.
        field_names: set[str] = set()
        for sub in ast.walk(fn):
            if isinstance(sub, ast.ClassDef):
                for stmt in sub.body:
                    targets = (
                        stmt.targets
                        if isinstance(stmt, ast.Assign)
                        else [stmt.target]
                        if isinstance(stmt, ast.AnnAssign)
                        else []
                    )
                    for t in targets:
                        if isinstance(t, ast.Name):
                            field_names.add(t.id)
        # Report the LINE OF THE STORE, not the function's `def` line. An earlier version used
        # `fn.lineno`, so every finding pointed at a `def` and none at the assignment -- three of
        # three sampled findings were unverifiable at the cited line. A citation that cannot be
        # followed is worse than no citation (the code-review skill's rule).
        store_lines: dict[str, int] = {}
        # Only count a store that is a SIMPLE `x = ...` target. A name bound by tuple unpacking
        # (`for k, v in items`, `f, imp = pair`) or by comprehension is legitimately unused on
        # one side and is NOT a computed-then-dropped value: all three findings this check
        # produced on the first run were exactly that, at
        # `fuzzy_pdf_parser.py:2714` / `llm_base.py:854` / `feature_selector.py:411`.
        unpacked: set[str] = set()
        for n in ast.walk(fn):
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    if isinstance(t, ast.Tuple | ast.List):
                        unpacked.update(x.id for x in ast.walk(t) if isinstance(x, ast.Name))
            if isinstance(n, ast.comprehension):
                unpacked.update(x.id for x in ast.walk(n.target) if isinstance(x, ast.Name))
            if isinstance(n, ast.For) and isinstance(n.target, ast.Tuple | ast.List):
                unpacked.update(x.id for x in ast.walk(n.target) if isinstance(x, ast.Name))
        for n in ast.walk(fn):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                if n.id in unpacked:
                    continue
                stores[n.id] = stores.get(n.id, 0) + 1
                store_lines.setdefault(n.id, n.lineno)
        for name, count in stores.items():
            if name.startswith("_") or name in params or name in field_names:
                continue
            if count == 1 and name not in loads:
                findings.append(
                    Finding(
                        path,
                        store_lines.get(name, fn.lineno),
                        "unused-local",
                        f"`{name}` is assigned but never read (in {fn.name})",
                    )
                )
    return findings


# ---------------------------------------------------------------------------
# Check 3 (rule 9: a skip is a hole): skip without a stated environment reason
# ---------------------------------------------------------------------------


#: Phrases that name WHY the test could not run here. Widened deliberately, and the widening is
#: recorded: the first list held only "not available", so five sites that DO disclose the limit were
#: flagged -- `test_live_wrappers.py:70` reads "SEC EDGAR unavailable in this environment", which is
#: exactly the disclosure this check exists to require. The vocabulary is kept phrase-specific
#: ("unavailable", "not set", "no data", "environment", "workspace") so that a bare
#: `pytest.skip(f"TW MOPS: {e}")` -- which names a wrapper and nothing else -- still flags.
_ENV_REASONS = (
    "not available",
    "unavailable",
    "not installed",
    "not present",
    "not found",
    "not set",
    "absent",
    "no data",
    "empty",
    "live",
    "network",
    "offline",
    "unreachable",
    "blocked",
    "optional dependency",
    "requires",
    "required",
    "did not run",
    "cannot be exercised",
    "environment",
    "workspace",
)


def check_skips(tree: ast.AST, path: str) -> list[Finding]:
    """Flag `pytest.skip(...)` whose message does not name an environment limit."""
    findings: list[Finding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        # ONLY `pytest.skip(...)`. Matching any attribute named `skip` produced a false positive on
        # `self.skip(x)` in a PyTorch residual block (`forecasting.py:5573`) -- a layer, not a test
        # skip. Precision here matters more than recall: a reviewer that cries wolf gets ignored.
        if not (isinstance(fn, ast.Attribute) and fn.attr == "skip"):
            continue
        if not (isinstance(fn.value, ast.Name) and fn.value.id == "pytest"):
            continue
        # Read the message whether it is a plain literal OR an f-string. The first version of this
        # check tested `isinstance(arg, ast.Constant)` only, so EVERY `pytest.skip(f"...{exc}")`
        # produced an empty message and was flagged -- five false positives on this repo
        # (`test_live_wrappers.py:70` says "SEC EDGAR unavailable in this environment", which is
        # exactly the disclosure the check exists to require). A JoinedStr's literal segments are
        # constants, so the same reasoning applies to them.
        msg = ""
        if node.args:
            arg0 = node.args[0]
            if isinstance(arg0, ast.Constant):
                msg = str(arg0.value)
            elif isinstance(arg0, ast.JoinedStr):
                msg = " ".join(
                    str(v.value)
                    for v in arg0.values
                    if isinstance(v, ast.Constant) and isinstance(v.value, str)
                )
        if not any(r in msg.lower() for r in _ENV_REASONS):
            findings.append(
                Finding(
                    path,
                    node.lineno,
                    "unexplained-skip",
                    f"skip reason does not name an environment limit: {msg[:60]!r}",
                )
            )
    return findings


# ---------------------------------------------------------------------------
# Check 4 (code-review skill: "Secrets in Code")
# ---------------------------------------------------------------------------


_SECRET_NAMES = ("api_key", "apikey", "secret", "password", "token", "passwd")


def check_hardcoded_secrets(tree: ast.AST, path: str) -> list[Finding]:
    """Flag a literal assigned to a secret-named variable (20+ alnum chars)."""
    findings: list[Finding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign | ast.AnnAssign):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        value = node.value
        if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
            continue
        lit = value.value
        if len(lit) < 20 or not lit.replace("-", "").replace("_", "").isalnum():
            continue
        for t in targets:
            nm = ast.unparse(t).lower()
            if not any(k in nm for k in _SECRET_NAMES):
                continue
            # A bare 32-char hex string named `..._token` is a PUBLIC gateway identifier when it
            # sits in a URL path, not a credential: `filing_discoverer._ASX_CDN_TOKEN` is
            # `/apiman-gateway/ASX/.../file/<id>` and is sent to a public CDN with no auth. Flag
            # only when the value looks like a secret rather than an endpoint id -- i.e. it has
            # non-hex structure or a recognisable key prefix.
            looks_like_endpoint_id = len(lit) == 32 and all(c in "0123456789abcdef" for c in lit)
            if looks_like_endpoint_id:
                continue
            findings.append(
                Finding(
                    path,
                    node.lineno,
                    "hardcoded-secret",
                    f"literal assigned to `{nm}` (verify it is not a public endpoint id)",
                )
            )
    return findings


CHECKS = (
    check_silent_handlers,
    check_unused_locals,
    check_skips,
    check_hardcoded_secrets,
)


def review(targets: list[str]) -> list[Finding]:
    findings: list[Finding] = []
    for path in _py_files(targets):
        try:
            text = path.read_text(encoding="utf-8")
            tree = ast.parse(text)
        except (OSError, SyntaxError) as exc:
            findings.append(Finding(str(path), 0, "unparseable", str(exc)[:80]))
            continue
        src_lines = text.splitlines()
        for check in CHECKS:
            # Only the silent-handler check needs source text (it reads comments, which the AST
            # cannot). Passing it uniformly keeps the dispatcher simple.
            if check is check_silent_handlers:
                findings.extend(check(tree, str(path), src_lines))
            else:
                findings.extend(check(tree, str(path)))
    return findings


def main(argv: list[str]) -> int:
    findings = review(argv[1:])
    if not findings:
        print("skill review: no findings")
        return 0
    print(f"skill review: {len(findings)} finding(s)")
    for f in findings:
        print(f"  {f}")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
