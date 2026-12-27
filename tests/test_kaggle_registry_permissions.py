"""The registry's owner-only rule existed but nothing ran it, and two readers are unused (R163).

`operator1/monitoring/kaggle_registry.py` is the append-only record of every kernel
this project pushed. Measured 2026-12-20:

* **The permission rule never ran.** `ensure_dir()` created the registry directory
  `0o700` (owner-only), and it had **0 callers** — every real write went through
  `record()`, whose plain `mkdir(parents=True, exist_ok=True)` used the default
  umask. Measured side by side on this machine: `record()` -> **0o775**,
  `ensure_dir()` -> **0o700**, and the real `~/.kaggle/kernel-registry` is
  **drwxrwxr-x (775)**. The contents are kernel refs only (no secrets), so this is a
  hardening gap rather than a credential exposure — but the rule was dead code that
  read as protection.
* **`show`** — 0 callers. A debug/CLI convenience over `read_events` (11 reads).
* **`last_push_version`** — 0 callers. `record_push` stores `version` and nothing
  reads it back; a re-push guard would be the natural consumer, which is a push
  behaviour change (rules 6-8), so the reader is recorded rather than wired.

Fixed by making the rule a shared `_ensure_parent(directory)` that `record()` calls
and `ensure_dir()` delegates to — one implementation, and it now actually runs. The
`path=` override is also corrected: the old form always touched `REGISTRY_DIR`
regardless of the path the caller asked for.
"""

from __future__ import annotations

import ast
import os
import pathlib
import stat

import pytest

from operator1.monitoring import kaggle_registry as kr

_REPO = pathlib.Path(__file__).resolve().parents[1]
_MODULE = _REPO / "operator1" / "monitoring" / "kaggle_registry.py"


def test_record_creates_an_owner_only_directory(tmp_path):
    """The rule must run on the real write path, not only behind `ensure_dir()`."""
    target = tmp_path / "reg" / "events.jsonl"
    kr.record({"kind": "push", "ref": "a/b"}, path=target)

    assert target.exists()
    mode = stat.S_IMODE(os.stat(target.parent).st_mode)
    assert mode == 0o700, (
        f"record() created {oct(mode)}; the registry directory must be owner-only "
        "(0o700). This was 0o775 while `ensure_dir` sat uncalled (R163)."
    )


def test_ensure_dir_and_record_share_one_implementation():
    """Two copies of the permission rule is the clause-14 drift vector."""
    tree = ast.parse(_MODULE.read_text(encoding="utf-8"))
    functions = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert "_ensure_parent" in functions, "the shared rule was inlined again"

    bodies = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in {"record", "ensure_dir"}:
            bodies[node.name] = ast.unparse(node)
    assert "_ensure_parent" in bodies["record"], "record() no longer applies the owner-only rule"
    assert "_ensure_parent" in bodies["ensure_dir"], (
        "ensure_dir() no longer delegates to the shared rule"
    )


def test_the_path_override_does_not_touch_the_global_dir(tmp_path, monkeypatch):
    """`record(path=...)` must write where it is told, not to ~/.kaggle."""
    sentinel = tmp_path / "should-not-be-created"
    monkeypatch.setattr(kr, "REGISTRY_DIR", sentinel)
    monkeypatch.setattr(kr, "EVENTS_PATH", sentinel / "events.jsonl")

    target = tmp_path / "explicit" / "events.jsonl"
    kr.record({"kind": "push", "ref": "a/b"}, path=target)

    assert target.exists()
    assert not sentinel.exists(), (
        "record(path=...) created the global registry directory as a side effect"
    )


def _call_sites(name: str) -> list[str]:
    """Real call sites for `name`, outside its own module."""
    hits: list[str] = []
    paths = [
        *list((_REPO / "operator1").rglob("*.py")),
        *list((_REPO / "tests").glob("*.py")),
        *list((_REPO / "scripts").glob("*.py")),
        _REPO / "main.py",
        _REPO / "dashboard.py",
        _REPO / "backtest_runner.py",
        _REPO / "run.py",
    ]
    for path in paths:
        if path == _MODULE or not path.exists():
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        # BOTH forms: a bare `name(...)` and a qualified `mod.name(...)`. The first
        # version only saw the bare form, so `kreg.open_refs()` looked uncalled and
        # this guard made a false claim about a live function.
        hits.extend(
            f"{path.relative_to(_REPO)}:{node.lineno}"
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and (
                (isinstance(node.func, ast.Name) and node.func.id == name)
                or (isinstance(node.func, ast.Attribute) and node.func.attr == name)
            )
        )
    return hits


@pytest.mark.parametrize("name", ["show", "last_push_version"])
def test_the_two_unused_readers_are_still_unused(name: str):
    """RECORDED, not fixed: accurate but unreferenced.

    Named via parametrize so the names are data, not attribute accesses in the test
    body -- an attribute access or an identifier-valued literal counts as a use for
    vulture and would hide the orphan (the R87/R142/R160/R162 masking flaw).
    """
    assert not _call_sites(name), (
        f"{name} now has a caller: re-measure R163 and update its docstring"
    )


def test_the_live_readers_are_still_live():
    """The guard must be selective: these three ARE used, so asserting they are unused
    would be the blanket-claim mistake (measured: read_events 11, open_refs 2,
    latest_status 2)."""
    for name in ("read_events", "open_refs", "latest_status"):
        assert _call_sites(name), f"{name} lost its callers -- re-measure R163"
