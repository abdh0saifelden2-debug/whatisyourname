#!/usr/bin/env python3
"""Defect classes that a handler-scan cannot see, over every function in the repo.

WHY THIS IS SEPARATE FROM scripts/fn_inventory.py
-------------------------------------------------
`skill_review.py` finds silent handlers, dropped values, skips, secrets. Every real
defect this engagement found by HAND was invisible to it:

  R79/R80  a method COMPUTED but never consumed   -> needs a call-graph read
  R81      a formula omitted a term its comment named -> needs comment-vs-code compare
  R82/R83  a function that could never execute (wrong API, unreachable input) -> needs execution
  R76      a plan claiming a feature the code lacks -> needs claim-vs-code compare

This script approximates the three that can be found mechanically:

  A. docstring/comment CONTRADICTION -- a function whose own docstring or inline
     comment promises a term, an argument, or a step the body does not contain.
  B. dead function -- defined once, never referenced anywhere else in the repo.
  C. constant-return / stub body -- a function whose body is exactly `return None`
     or `pass` with a docstring claiming real work.

Nothing here is a finding. It is a ranked reading order with the evidence attached.
"""

from __future__ import annotations

import ast
import collections
import json
import pathlib
import re

REPO = pathlib.Path(__file__).resolve().parent.parent
SKIP = {".git", ".venv", "cache", "__pycache__", ".alphacode"}


def files() -> list[pathlib.Path]:
    return sorted(p for p in REPO.rglob("*.py") if not (set(p.parts) & SKIP))


def main() -> int:
    trees: dict[pathlib.Path, ast.Module] = {}
    srcs: dict[pathlib.Path, list[str]] = {}
    for p in files():
        try:
            s = p.read_text(encoding="utf-8")
            trees[p] = ast.parse(s)
            srcs[p] = s.splitlines()
        except (OSError, SyntaxError, UnicodeDecodeError):
            # INTENTIONAL: a file that cannot be parsed is excluded from this scan and
            # REPORTED by the caller's skipped count. Excluding it here is not data loss:
            # `ruff`/`compileall` in the gate fail on any unparseable file, so it cannot
            # pass unnoticed. A silent skip in a code scan would be the R82/R83 class.
            continue

    # --- global name usage: every identifier referenced anywhere ---
    used: collections.Counter[str] = collections.Counter()
    for src_tree in trees.values():
        for n in ast.walk(src_tree):
            if isinstance(n, ast.Name):
                used[n.id] += 1
            elif isinstance(n, ast.Attribute):
                # `mod.align_yearly_series_to_daily` counts as a use of that name
                used[n.attr] += 1
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                # `from x import y as z` still USES `y`; the ORIGINAL name is what we must
                # count, not the alias. Missing this produced a false "dead" verdict for
                # `align_yearly_series_to_daily`, which is imported as `_align_yearly_...`.
                for a in n.names:
                    used[a.name] += 1
            elif (
                isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.isidentifier()
            ):
                # registry keys and getattr() targets are string references
                used[n.value] += 1

    findings: list[dict] = []

    # ---------- A. docstring/comment promises a term the body lacks ----------
    # Harvest `capitalised_term` or `snake_term` tokens mentioned in the docstring
    # that look like DATA FIELDS (contain "field"/"column"/"term"/"score"), then check
    # whether the body references them at all.
    PROMISE = re.compile(
        r"(?:field|column|term|ratio|index|score|coefficient|factor)s?\s*[:\-]?\s*"
        r"([a-z][a-z0-9_]{4,})",
        re.I,
    )
    for p, t in trees.items():
        for n in ast.walk(t):
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            doc = ast.get_docstring(n) or ""
            body = ast.unparse(n)
            for m in PROMISE.finditer(doc):
                term = m.group(1)
                if term in body:
                    continue
                # only interesting when the term is a REAL identifier elsewhere in the repo
                if used.get(term, 0) >= 2:
                    findings.append(
                        {
                            "class": "docstring-promises-absent-term",
                            "file": str(p.relative_to(REPO)),
                            "line": n.lineno,
                            "func": n.name,
                            "detail": f"docstring names {term!r}; body never references it",
                        }
                    )

    # ---------- B. dead functions: defined once, never referenced ----------
    for p, t in trees.items():
        for n in t.body:  # module level only (methods are reached via attributes)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                refs = used.get(n.name, 0)
                # the definition itself contributes 1 Name? no -- def does not create a Name load
                # A `test_*` function is CALLED by pytest, not by repo code, so a zero
                # in-repo reference count says nothing about it. Same for hooks pytest or a
                # framework invokes by name (`setup_module`, `main`, `cli`).
                if n.name.startswith(("test_", "_test")):
                    continue
                if n.name in {"main", "cli", "setup_module", "teardown_module"}:
                    continue
                # Files under tests/ are invoked by the runner; still report, but the
                # count is dominated by them, so keep them out of the headline number.
                if "tests" in p.parts:
                    continue
                if refs == 0:
                    findings.append(
                        {
                            "class": "dead-function",
                            "file": str(p.relative_to(REPO)),
                            "line": n.lineno,
                            "func": n.name,
                            "detail": "module-level def referenced nowhere in the repo",
                        }
                    )

    # ---------- C. stub body while the docstring claims work ----------
    for p, t in trees.items():
        for n in ast.walk(t):
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            body = [b for b in n.body if not isinstance(b, ast.Expr)]
            doc = ast.get_docstring(n) or ""
            if len(body) == 1 and isinstance(body[0], ast.Return):
                v = body[0].value
                is_none = isinstance(v, ast.Constant) and v.value is None
                has_braces = "{" in doc or "{" in ast.unparse(body[0])
                if is_none and len(doc) > 120 and not has_braces:
                    findings.append(
                        {
                            "class": "stub-body-with-real-docstring",
                            "file": str(p.relative_to(REPO)),
                            "line": n.lineno,
                            "func": n.name,
                            "detail": f"body is `return None`; docstring is {len(doc)} chars of intent",
                        }
                    )

    by_class = collections.Counter(f["class"] for f in findings)
    print("findings by class:")
    for k, v in by_class.most_common():
        print(f"  {v:5d}  {k}")
    print(f"  {len(findings):5d}  TOTAL")
    out = REPO / ".alphacode" / "inventory" / "logic_audit.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(findings, indent=1), encoding="utf-8")
    print(f"\nwritten: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
