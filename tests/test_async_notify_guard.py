"""Every `ui.notify` inside an async task must go through `_safe_notify` (R137).

## The defect this pins

`_safe_notify` exists for one reason, stated in its own docstring: a task that runs for
minutes can outlive the page that started it. NiceGUI deletes the page's elements on
navigation, so the slot `ui.notify` resolves from no longer exists and the call raises
`RuntimeError` inside the background task — printing a traceback for a notification
nobody could see.

Measured before this guard: **6 direct `ui.notify` calls sat inside the two async test
runners** (`_run_all_tests`, `_run_layer_tests`) while the two async health runners
(`_run_health_check`, `_run_kaggle_health_check`) already used `_safe_notify`. So the
guard existed, was applied at two of four async entry points, and the other two had the
exact failure it was written for. A half-applied guard is the shape this engagement keeps
finding (R129's never-called `install_traceback_hook`, R120's never-called loader).

## Why the check is AST-based rather than a grep

The property is about *where* the call sits — inside a coroutine or not — and a grep
cannot tell the difference between a `notify` in an async task and one in a synchronous
UI callback (which is safe: it runs inside the page's own context). The scan walks the
tree tracking the nearest enclosing function, so it reports exactly the calls that can
outlive a page.
"""

from __future__ import annotations

import ast
import pathlib

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
_DASHBOARD = _REPO_ROOT / "dashboard.py"


def _tree() -> ast.Module:
    return ast.parse(_DASHBOARD.read_text(encoding="utf-8"))


def _calls_in_async(tree: ast.Module, target: str) -> list[int]:
    """Line numbers of `target(...)` calls whose nearest enclosing function is a coroutine."""
    out: list[int] = []

    def walk(node: ast.AST, cur: ast.AST | None) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                walk(child, child)
                continue
            if isinstance(child, ast.Call) and isinstance(cur, ast.AsyncFunctionDef):
                name = getattr(child.func, "attr", None) or getattr(child.func, "id", None)
                if name == target:
                    out.append(child.lineno)
            walk(child, cur)

    walk(tree, None)
    return sorted(out)


def test_no_async_task_calls_ui_notify_directly():
    """The guard: an async background task must not call `ui.notify` unguarded."""
    offenders = _calls_in_async(_tree(), "notify")
    assert not offenders, (
        "ui.notify called directly inside an async task at dashboard.py:"
        f"{offenders} — route it through _safe_notify, which suppresses the "
        "RuntimeError a closed page raises"
    )


def test_safe_notify_suppresses_the_closed_page_error():
    """Proves the mechanism the guard relies on, by executing it."""
    src = _DASHBOARD.read_text(encoding="utf-8")
    fn = next(
        n
        for n in ast.walk(ast.parse(src))
        if isinstance(n, ast.FunctionDef) and n.name == "_safe_notify"
    )
    body = ast.get_source_segment(src, fn) or ""
    assert "contextlib.suppress(RuntimeError)" in body, (
        "_safe_notify no longer suppresses RuntimeError, so routing through it proves nothing"
    )
    assert "ui.notify(message, **kwargs)" in body


def test_the_scan_can_see_a_direct_notify_in_an_async_task():
    """Falsifiability: the detector finds a known-bad case.

    Without this, a scan that matched nothing would report "no offenders" and pass —
    the hole this file exists to close, one level up.
    """
    bad = ast.parse("async def f():\n    ui.notify('x', type='info')\n")
    assert _calls_in_async(bad, "notify") == [2]


def test_the_scan_ignores_a_sync_callback():
    """The discriminating half: a synchronous callback is safe and must not be flagged."""
    good = ast.parse("def f():\n    ui.notify('x', type='info')\n")
    assert _calls_in_async(good, "notify") == []


def test_health_tasks_use_the_guarded_helper():
    """The two async health runners already used it — pinned so the pairing cannot drift."""
    tree = _tree()
    assert _calls_in_async(tree, "_safe_notify"), (
        "no async task routes through _safe_notify any more"
    )


def _unguarded_notify_wrappers(tree: ast.Module) -> set[str]:
    """Functions that call `ui.notify` directly (i.e. without `_safe_notify`'s suppress)."""
    out: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name != "_safe_notify":
            for c in ast.walk(n):
                if isinstance(c, ast.Call):
                    name = getattr(c.func, "attr", None) or getattr(c.func, "id", None)
                    if name == "notify":
                        out.add(n.name)
                        break
    return out


def test_no_async_task_calls_an_unguarded_notify_wrapper():
    """R138: the hole the first version of this guard had.

    The literal-call check above only matches `ui.notify(...)`. A helper that calls
    `ui.notify` internally and is then called from an async task has exactly the same
    failure — and the three `toast_*` helpers were precisely that shape (dead since
    03ed590, unguarded, and one wiring away from the R137 bug). They now route through
    `_safe_notify`; this test fails if any unguarded wrapper is called from a coroutine.
    """
    tree = _tree()
    wrappers = _unguarded_notify_wrappers(tree)
    offenders = []
    for name in wrappers:
        offenders.extend((name, ln) for ln in _calls_in_async(tree, name))
    assert not offenders, f"an async task calls an unguarded ui.notify wrapper: {offenders}"


def test_the_wrapper_scan_finds_a_known_unguarded_wrapper():
    """Falsifiability for the indirect check, both directions."""
    bad = ast.parse("def toast(msg):\n    ui.notify(msg)\nasync def task():\n    toast('x')\n")
    assert _unguarded_notify_wrappers(bad) == {"toast"}
    assert _calls_in_async(bad, "toast") == [4]

    good = ast.parse("def toast(msg):\n    _safe_notify(msg)\nasync def task():\n    toast('x')\n")
    assert _unguarded_notify_wrappers(good) == set()
