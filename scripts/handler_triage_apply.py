#!/usr/bin/env python3
"""Apply silent-handler triage decisions to a file, bottom-up.

Sites are (lineno, mode, payload):
  'intentional' -> keep `pass`/`continue` but state WHY, in the handler body
  'log'         -> emit logger.debug(payload) before the fallthrough

Two rules learned the hard way in this sweep:
  1. Descending order is MANDATORY. A replacement that changes the line count
     shifts every later site's index; running top-down corrupted two edits.
  2. A comment appended to the `except` line can exceed the 100-char limit and
     force ruff to reformat the handler into a multi-line `except (`. Notes
     therefore ALWAYS go in the body, wrapped to fit, and the marker token
     `INTENTIONAL` lives on a body line (scripts/skill_review.py scans the
     handler's full line range for it).

3. THIS MODULE ONLY EDITS HANDLERS. It must never rename identifiers. A helper
   that "fixed unused locals" lived here briefly and, run over an untracked test,
   renamed a fake's class attribute from Ticker to _Ticker. The resolver then hit
   AttributeError inside a `try` that logs at DEBUG, silently fell back to a proxy,
   and 12 tests failed with symptom values pointing at the wrong cause. Renaming is
   only safe for a name provably local to a function: an attribute of an injected
   fake, a dataclass field, and a ClassVar are indistinguishable to an AST visitor
   and all break a contract. Ledger R74.
"""

from __future__ import annotations

import ast
import pathlib
import textwrap


def apply(path: pathlib.Path, sites: list[tuple[int, str, str]], *, limit: int = 100) -> None:
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)

    for ln, mode, payload in sorted(sites, key=lambda s: -s[0]):
        i = ln - 1
        head, body_stmt = lines[i], lines[i + 1]
        ind = head[: len(head) - len(head.lstrip())]
        assert head.lstrip().startswith("except "), f"L{ln}: not a handler: {head!r}"
        stmt = body_stmt.split("#")[0].strip()
        assert stmt in ("pass", "continue", "break"), f"L{ln + 1}: {body_stmt!r}"
        kind = head.rstrip("\n")
        # A 'log' payload that references `exc` needs the handler to bind it, or
        # the result is a NameError at runtime (ruff F821 catches it, but only if
        # ruff happens to run on this file).
        if mode == "log" and "exc" in payload and " as " not in kind:
            assert kind.endswith(":"), repr(kind)
            kind = kind[:-1] + " as exc:"

        if mode == "intentional":
            wrapped = textwrap.wrap("INTENTIONAL: " + payload, width=max(40, limit - len(ind) - 4))
            repl = [f"{kind}\n"]
            repl += [f"{ind}    # {w}\n" for w in wrapped]
            repl.append(body_stmt)
        elif mode == "log":
            note, _, call = payload.partition("||")
            wrapped = textwrap.wrap("INTENTIONAL: " + note, width=max(40, limit - len(ind) - 4))
            repl = [f"{kind}\n"]
            repl += [f"{ind}    # {w}\n" for w in wrapped]
            call = call.strip()
            # EVERY line of the call must carry the handler's indentation; emitting
            # only the first indented line produced a hanging indent that ruff then
            # reformatted (and once, an IndentationError).
            repl += [f"{ind}    {ln2.strip()}\n" for ln2 in call.splitlines() if ln2.strip()]
            # Keep `continue`/`break` (control flow), but DROP `pass`: with a call in
            # the body it is redundant and ruff flags it as PIE790.
            if stmt != "pass":
                repl.append(body_stmt)
        else:
            raise SystemExit(f"unknown mode {mode!r}")

        lines[i : i + 2] = repl

    out = "".join(lines)
    ast.parse(out)
    path.write_text(out, encoding="utf-8")
    ast.parse(path.read_text(encoding="utf-8"))
    over = [(n, len(text)) for n, text in enumerate(out.splitlines(), 1) if len(text) > limit]
    print(
        f"{path}: {len(sites)} site(s) applied; compiles OK"
        + (f"; WARNING {len(over)} line(s) over {limit}" if over else "")
    )
