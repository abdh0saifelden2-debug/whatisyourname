"""Append-only record of every kernel this project pushed.

The community's skill (``odixe06/experiment:.agents/skills/kaggle-push``) is
explicit that the registry *is* the inventory:

    "The registry is the inventory. Read it to find out what runs where."

Without one, a run cannot answer the three questions that matter when Kaggle is
slow: what is already open, when was it pushed, and has it finished. Our previous
state was a single ``last_push.json`` that overwrote itself, so a stuck kernel left
no trace and a re-push looked like the only option.

JSONL, append-only: a truncated tail costs at most one line and history is never
rewritten. No new dependency.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

REGISTRY_DIR = Path.home() / ".kaggle" / "kernel-registry"
EVENTS_PATH = REGISTRY_DIR / "events.jsonl"

# Statuses that mean the kernel will not report again without a new push.
TERMINAL_STATUSES = frozenset({"COMPLETE", "ERROR", "CANCELLED", "DELETED"})


def _now() -> str:
    return datetime.now(UTC).isoformat()


def record(event: dict[str, Any], *, path: Path | None = None) -> Path:
    """Append one event. Never raises on a write failure.

    A registry write is instrumentation; it must not be able to fail a push that
    would otherwise succeed. A failure is logged instead.
    """
    target = path or EVENTS_PATH
    entry = {"at": _now(), **event}
    try:
        # Ledger R163: `ensure_dir()` owns the owner-only rule, and NOTHING CALLED IT,
        # so `mkdir` here created the directory with the default umask. Measured on
        # this machine: `record()` produced mode 0o775 while `ensure_dir()` produces
        # 0o700 -- and the real `~/.kaggle/kernel-registry` is 0o775. The contents are
        # only kernel refs (no secrets), so this is a hardening gap, not an exposure;
        # the rule now actually runs instead of sitting behind an uncalled function.
        _ensure_parent(target.parent)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, default=str) + "\n")
    except OSError as exc:
        logger.warning("Could not write the kernel registry (%s): %s", target, exc)
    return target


def record_push(
    ref: str,
    *,
    version: int | str | None = None,
    accelerator: str = "cpu",
    project: str = "",
    tag: str = "",
    no_run: bool = False,
    path: Path | None = None,
) -> None:
    """Record one push, with the exact version when the API returned it."""
    record(
        {
            "kind": "push",
            "ref": ref,
            "version": version,
            "accelerator": accelerator,
            "project": project,
            "tag": tag,
            "no_run": no_run,
        },
        path=path,
    )


def record_status(ref: str, status: str, *, note: str = "", path: Path | None = None) -> None:
    """Record a status observation (or a terminal transition)."""
    record({"kind": "status", "ref": ref, "status": status, "note": note}, path=path)


def read_events(path: Path | None = None) -> list[dict[str, Any]]:
    """All events, oldest first. A malformed line is skipped, not fatal."""
    target = path or EVENTS_PATH
    try:
        lines = target.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    out: list[dict[str, Any]] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError as exc:
            # INTENTIONAL: a torn JSONL line is skipped from the registry read.
            logger.debug("kaggle_registry: skipping malformed line: %s", exc)
            continue
    return out


def latest_status() -> dict[str, str]:
    """Most recent status per ref."""
    statuses: dict[str, str] = {}
    for event in read_events():
        if event.get("kind") == "status":
            ref = str(event.get("ref", ""))
            if ref:
                statuses[ref] = str(event.get("status", ""))
    return statuses


def open_refs() -> list[str]:
    """Refs pushed but never recorded as terminal -- the ones worth querying.

    Deliberately does not query Kaggle: mass status scans get the host throttled
    (the community records Kaggle then answering 404 for every kernel). Callers
    refresh only these refs, one at a time.
    """
    statuses = latest_status()
    pushed: list[str] = []
    seen: set[str] = set()
    for event in read_events():
        if event.get("kind") != "push":
            continue
        ref = str(event.get("ref", ""))
        if not ref or ref in seen:
            continue
        seen.add(ref)
        if statuses.get(ref, "").upper() not in TERMINAL_STATUSES:
            pushed.append(ref)
    return pushed


def show(ref: str) -> list[dict[str, Any]]:
    """Full history of one kernel, oldest first.

    Ledger R163: **0 callers.** A debug/CLI convenience over :func:`read_events`,
    which IS read (11 sites) -- accurate but unused, so it is left in place rather
    than deleted (clause 15: never bulk-delete a documented stub).
    """
    return [e for e in read_events() if str(e.get("ref", "")) == ref]


def last_push_version(ref: str) -> int | str | None:
    """The version of the most recent push of *ref*, if recorded.

    Ledger R163: **0 callers.** `record_push` stores ``version`` and nothing reads it
    back; a re-push guard would be the natural consumer, but adding one changes push
    behaviour (rules 6-8), so the reader is recorded as unused rather than wired.
    """
    for event in reversed(read_events()):
        if event.get("kind") == "push" and str(event.get("ref", "")) == ref:
            return event.get("version")
    return None


def _ensure_parent(directory: Path) -> None:
    """Create *directory* owner-only. The rule `record()` and :func:`ensure_dir` share.

    Ledger R163: this logic was reachable ONLY through `ensure_dir()`, which nothing
    called, so every real write created the directory with the default umask. Taking
    *directory* as a parameter is also what makes the ``path=`` override in
    :func:`record` correct -- the old form always touched ``REGISTRY_DIR`` whatever
    path the caller asked for.
    """
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    with contextlib.suppress(OSError):  # platform without chmod semantics
        os.chmod(directory, 0o700)


def ensure_dir() -> Path:
    """Create the registry directory (owner-only) and return it.

    Ledger R163: **0 callers.** The behaviour it owns is now applied by
    :func:`record` through the shared :func:`_ensure_parent`, so the rule runs
    whether or not anyone calls this. Kept as the explicit-creation entry point.
    """
    _ensure_parent(REGISTRY_DIR)
    return REGISTRY_DIR
