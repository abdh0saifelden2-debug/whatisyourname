#!/usr/bin/env python3
"""Exhaustive function inventory: every def/class, its objective, and a defect scan.

WHY THIS EXISTS
---------------
A "read every line" request over 211k LOC cannot be honoured literally in one session,
and pretending otherwise would be the worst outcome: a report that implies coverage it
does not have. What CAN be exhaustive is *structural* inspection -- every one of the
6,105 functions is visited by the AST, its stated objective (docstring) recorded, and
its body analysed for the defect classes this engagement has actually found.

The output is a per-file log: for each function, what it claims to do, what it
touches, and any suspicion worth a human read. Suspicion is NOT a finding; it is a
reading order.

Usage:
  python scripts/fn_inventory.py            # whole repo -> .alphacode/inventory/
  python scripts/fn_inventory.py FILE ...   # subset
"""

from __future__ import annotations

import ast
import json
import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
SKIP = {".git", ".venv", "cache", "__pycache__", ".alphacode"}


def py_files(paths: list[str]) -> list[pathlib.Path]:
    if paths:
        out = []
        for a in paths:
            q = pathlib.Path(a)
            out.extend([q] if q.is_file() else sorted(q.rglob("*.py")))
        return [q for q in out if not (set(q.parts) & SKIP)]
    return sorted(p for p in REPO.rglob("*.py") if not (set(p.parts) & SKIP))


def doc_summary(node: ast.AST) -> str:
    d = ast.get_docstring(node) or ""
    if not d:
        return ""
    first = d.strip().split("\n")[0].strip()
    return first[:150]


def params(node) -> str:
    a = node.args
    names = [x.arg for x in a.posonlyargs + a.args]
    if a.vararg:
        names.append("*" + a.vararg.arg)
    names += [x.arg for x in a.kwonlyargs]
    if a.kwarg:
        names.append("**" + a.kwarg.arg)
    return ", ".join(names)


#: Same contract as scripts/skill_review.py: a handler whose body states WHY it may be
#: silent is an ANSWER, not a defect. Without this the inventory re-reports ~140 sites
#: that were already read and adjudicated in ledger R70.
_RATIONALE_MARKERS = ("INTENTIONAL", "not a swallow", "is the control flow")


class FuncScan(ast.NodeVisitor):
    """Per-function signals. Each is a READING CUE, never a verdict."""

    def __init__(self, src_lines: list[str] | None = None) -> None:
        self.src_lines = src_lines or []
        self.returns = 0
        self.bare_except = 0
        self.silent_handlers = 0
        self.mutable_defaults = 0
        self.asserts = 0
        self.broad_raise = 0
        self.div_by_name = 0
        self.todo = 0
        self.not_impl = 0
        self.try_count = 0

    def visit_Return(self, node):
        self.returns += 1

    def visit_Try(self, node):
        self.try_count += 1
        for h in node.handlers:
            if h.type is None:
                self.bare_except += 1
            body = [b for b in h.body if not isinstance(b, ast.Expr)]
            if len(body) == 1 and isinstance(body[0], (ast.Pass, ast.Continue)):
                seg = "\n".join(self.src_lines[h.lineno - 1 : getattr(h, "end_lineno", h.lineno)])
                if not any(m in seg for m in _RATIONALE_MARKERS):
                    self.silent_handlers += 1
        self.generic_visit(node)

    def visit_Assert(self, node):
        self.asserts += 1

    def visit_Raise(self, node):
        if isinstance(node.exc, ast.Call) and getattr(node.exc.func, "id", "") == "Exception":
            self.broad_raise += 1


def scan_function(node, is_async=False, src_lines=None) -> dict:
    s = FuncScan(src_lines)
    for stmt in node.body:
        s.visit(stmt)
    # mutable default arguments: a real, classic bug source
    mut = 0
    for d in list(node.args.defaults) + [d for d in node.args.kw_defaults if d]:
        if isinstance(d, (ast.List, ast.Dict, ast.Set)):
            mut += 1
    # TODO / NotImplemented markers -> an objective that is not met
    body_text = ast.unparse(node)
    todo = body_text.count("TODO") + body_text.count("FIXME")
    ni = body_text.count("NotImplementedError")
    doc = doc_summary(node)
    kind = "async def" if is_async else "def"
    return {
        "kind": kind,
        "name": node.name,
        "line": node.lineno,
        "end": getattr(node, "end_lineno", node.lineno),
        "params": params(node),
        "objective": doc,
        "undocumented": not doc,
        "returns": s.returns,
        "bare_except": s.bare_except,
        "silent_handlers": s.silent_handlers,
        "mutable_defaults": mut,
        "todo_markers": todo,
        "not_implemented": ni,
        "loc": (getattr(node, "end_lineno", node.lineno) - node.lineno + 1),
    }


def scan_file(p: pathlib.Path) -> dict | None:
    try:
        src = p.read_text(encoding="utf-8")
        tree = ast.parse(src)
        src_lines = src.splitlines()
    except (OSError, SyntaxError, UnicodeDecodeError):
        return None
    funcs, classes = [], []
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef):
            funcs.append(scan_function(n, src_lines=src_lines))
        elif isinstance(n, ast.AsyncFunctionDef):
            funcs.append(scan_function(n, is_async=True, src_lines=src_lines))
        elif isinstance(n, ast.ClassDef):
            classes.append(
                {
                    "name": n.name,
                    "line": n.lineno,
                    "bases": [ast.unparse(b) for b in n.bases],
                    "objective": doc_summary(n),
                }
            )
    mod_doc = doc_summary(tree)
    return {
        "file": str(p.relative_to(REPO)),
        "loc": src.count("\n") + 1,
        "module_objective": mod_doc,
        "functions": sorted(funcs, key=lambda f: f["line"]),
        "classes": sorted(classes, key=lambda c: c["line"]),
    }


def main() -> int:
    targets = py_files(sys.argv[1:])
    out_dir = REPO / ".alphacode" / "inventory"
    out_dir.mkdir(parents=True, exist_ok=True)
    records, skipped = [], []
    for p in targets:
        r = scan_file(p)
        if r is None:
            skipped.append(str(p))
        else:
            records.append(r)

    (out_dir / "inventory.json").write_text(json.dumps(records, indent=1), encoding="utf-8")

    # Per-file markdown log: what each function claims, and any reading cue.
    lines = ["# Function inventory — every def, with its stated objective", ""]
    total_fn = 0
    for r in records:
        total_fn += len(r["functions"])
        lines.append(
            f"## `{r['file']}`  ({r['loc']} LOC, {len(r['functions'])} fn, {len(r['classes'])} cls)"
        )
        if r["module_objective"]:
            lines.append(f"> {r['module_objective']}")
        lines.extend(
            f"- **class `{c['name']}`** L{c['line']}"
            + (f" — {c['objective']}" if c["objective"] else " — *no docstring*")
            for c in r["classes"]
        )
        for f in r["functions"]:
            flags = []
            if f["silent_handlers"]:
                flags.append(f"{f['silent_handlers']} silent handler(s)")
            if f["bare_except"]:
                flags.append(f"{f['bare_except']} bare except")
            if f["mutable_defaults"]:
                flags.append(f"{f['mutable_defaults']} mutable default")
            if f["not_implemented"]:
                flags.append("NotImplementedError")
            if f["todo_markers"]:
                flags.append(f"{f['todo_markers']} TODO/FIXME")
            mark = ("  ⚠ " + "; ".join(flags)) if flags else ""
            obj = f["objective"] or "*no docstring*"
            lines.append(
                f"  - `{f['name']}({f['params'][:70]})` L{f['line']} [{f['loc']}L] — {obj}{mark}"
            )
        lines.append("")
    (out_dir / "inventory.md").write_text("\n".join(lines), encoding="utf-8")

    print(f"files scanned : {len(records)}")
    print(f"files skipped : {len(skipped)}")
    print(f"functions     : {total_fn}")
    print(f"written       : {out_dir / 'inventory.md'}")
    print(f"                {out_dir / 'inventory.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
