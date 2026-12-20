#!/usr/bin/env python3
"""Dump every silent-handler site with enough context to classify it.

Why this exists
---------------
The sweep kept mis-classifying sites because a 6-line excerpt hides whether the
handler is (a) a real data drop, (b) control flow that the caller already
handles, or (c) an optional-dependency guard. Reading the *AST body* plus the
enclosing scope and the `try` that owns the handler makes the call decidable
without guessing.

Usage:  python scripts/handler_triage.py FILE [FILE ...]
"""

from __future__ import annotations

import ast
import pathlib
import sys


def dump(path: pathlib.Path) -> int:
    src = path.read_text(encoding="utf-8")
    lines = src.splitlines()
    tree = ast.parse(src)

    # enclosing def/class for a line, innermost-last
    scopes: list[tuple[int, str]] = [
        (n.lineno, n.name)
        for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    ]

    def owner(ln: int) -> str:
        best = [(line, nm) for line, nm in scopes if line < ln]
        if not best:
            return "<module>"
        best.sort()
        return ".".join(nm for _, nm in best[-2:])

    count = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler):
            continue
        # only the handler slice is a candidate; report body shape
        body_names = [type(b).__name__ for b in node.body]
        only_pass = body_names == ["Pass"]
        only_cont = body_names == ["Continue"]
        if not (only_pass or only_cont):
            continue  # logs / raises already; skill review ignores these
        count += 1
        kind = ast.unparse(node.type) if node.type else "bare"
        ln = node.lineno
        print(f"### L{ln}  in {owner(ln)}()   except {kind} -> {body_names}")
        # the try that owns it: nearest preceding 'try:' at same-or-less indent
        ind = len(lines[ln - 1]) - len(lines[ln - 1].lstrip())
        for j in range(ln - 2, max(0, ln - 60), -1):
            s = lines[j]
            if s.strip() == "try:" and (len(s) - len(s.lstrip())) == ind:
                print(f"    try@{j + 1}: {s.strip()}")
                break
        lo, hi = max(0, ln - 5), min(len(lines), ln + 3)
        for i in range(lo, hi):
            mark = ">>" if i + 1 == ln else "  "
            print(f"  {mark}{i + 1:5d}: {lines[i][:96]}")
        print()
    return count


def main() -> int:
    total = 0
    for arg in sys.argv[1:]:
        p = pathlib.Path(arg)
        n = dump(p)
        print(f"===== {arg}: {n} silent handler(s) =====\n")
        total += n
    print(f"TOTAL: {total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
