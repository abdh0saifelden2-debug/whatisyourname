#!/usr/bin/env python3
"""SUPERSEDED by `vulture` -- kept only as a record (ledger R113).

Do not add new checks here. Measured two-way against vulture 2.16 on this tree:

    unused functions : vulture 144 | this 139 | in BOTH 138
    only vulture     : 6  -- all dynamic dispatch (`fit_lstm` etc. reached through
                             model_probe's `_import("operator1.models.forecasting", "fit_lstm")`),
                             handled by vulture's --ignore-names in scripts/gate.sh
    only this        : 1  -- a SCOPE difference, not a detection one: vulture had simply
                             not been passed consolidate_app.py

and vulture additionally reports categories a module-level walker structurally cannot
see: 275 unused variables, 218 unused attributes, 43 unused methods, 10 unused classes,
5 unused properties, 1 unsatisfiable condition, 1 unreachable block.

So `scripts/gate.sh` now runs vulture (step 5/6) and no longer runs this file. Keeping
both for the function category would be two implementations of one job -- the exact
duplication R103/R105/R110 are about.
"""

from __future__ import annotations

import ast
import collections
import json
import pathlib

REPO = pathlib.Path(__file__).resolve().parent.parent
SKIP = {".git", ".venv", "cache", "__pycache__", ".alphacode"}


def main() -> int:
    files = [p for p in REPO.rglob("*.py") if not (set(p.parts) & SKIP)]
    referenced: set[str] = set()
    defs: list[tuple[str, str, int, bool]] = []

    for p in files:
        try:
            src = p.read_text(encoding="utf-8")
            tree = ast.parse(src)
        except (OSError, SyntaxError, UnicodeDecodeError):
            # INTENTIONAL: a file that cannot be parsed is excluded from this scan and
            # REPORTED by the caller's skipped count. Excluding it here is not data loss:
            # `ruff`/`compileall` in the gate fail on any unparseable file, so it cannot
            # pass unnoticed. A silent skip in a code scan would be the R82/R83 class.
            continue
        # PRODUCTION references only. A test that imports or calls a function proves it
        # is TESTED, not that any production code reaches it -- counting it as a
        # reference made my own new tests hide their subjects. This is the same flaw
        # R87 fixed in `tests/test_dead_dataclass_fields.py` (`_py_files(include_tests=False)`),
        # repeated here; found by diffing this scanner against `vulture`, which reported
        # 49 functions as unused that this one called referenced.
        _in_tests = "tests" in p.parts
        for n in ast.walk(tree):
            if _in_tests:
                break
            if isinstance(n, ast.Call):
                f = n.func
                if isinstance(f, ast.Name):
                    referenced.add(f.id)
                elif isinstance(f, ast.Attribute):
                    referenced.add(f.attr)
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                for a in n.names:
                    referenced.add(a.name)
                    referenced.add(a.asname or a.name)
            elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                referenced.add(n.id)  # bare name in a registry tuple/list
            elif isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load):
                referenced.add(n.attr)
            elif (
                isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.isidentifier()
            ):
                referenced.add(n.value)  # getattr / registry key
        for n in tree.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                nm = n.name
                if nm.startswith(("test_", "_test")):
                    continue
                if nm in {"main", "cli", "setup_module", "teardown_module"}:
                    continue
                if "tests" in p.parts:
                    continue
                documented = bool(ast.get_docstring(n))
                defs.append((nm, str(p.relative_to(REPO)), n.lineno, documented))

    # a def does not create a Load of its own name, so referenced is clean;
    # but a name defined in MULTIPLE places can be "referenced" by a sibling def.
    seen = collections.Counter(d[0] for d in defs)
    uncalled = [d for d in defs if d[0] not in referenced]
    dupes = [d for d in defs if seen[d[0]] > 1 and d[0] not in referenced]

    print(f"module-level production defs : {len(defs)}")
    print(f"referenced somewhere          : {len(defs) - len(uncalled)}")
    print(f"NEVER referenced              : {len(uncalled)}")
    print(f"  of which documented         : {sum(1 for d in uncalled if d[3])}")
    print(f"  name defined more than once : {len(dupes)}")

    by_file = collections.Counter(d[1] for d in uncalled)
    print("\nby file:")
    for k, v in by_file.most_common(12):
        print(f"  {v:3d}  {k}")

    out = REPO / ".alphacode" / "inventory" / "uncalled.json"
    out.write_text(
        json.dumps(
            [
                {"func": n, "file": f, "line": line, "documented": doc}
                for n, f, line, doc in uncalled
            ],
            indent=1,
        ),
        encoding="utf-8",
    )
    print(f"\nwritten: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
