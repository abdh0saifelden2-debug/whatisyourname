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
        target.parent.mkdir(parents=True, exist_ok=True)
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
        except json.JSONDecodeError:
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
    """Full history of one kernel, oldest first."""
    return [e for e in read_events() if str(e.get("ref", "")) == ref]


def last_push_version(ref: str) -> int | str | None:
    """The version of the most recent push of *ref*, if recorded."""
    for event in reversed(read_events()):
        if event.get("kind") == "push" and str(event.get("ref", "")) == ref:
            return event.get("version")
    return None


def ensure_dir() -> Path:
    """Create the registry directory (owner-only) and return it."""
    REGISTRY_DIR.mkdir(parents=True, mode=0o700, exist_ok=True)
    with contextlib.suppress(OSError):  # platform without chmod semantics
        os.chmod(REGISTRY_DIR, 0o700)
    return REGISTRY_DIR
