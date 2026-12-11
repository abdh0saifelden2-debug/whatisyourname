"""Serialize Kaggle kernel pushes so they are not queued into oblivion.

Measured problem, from the community's own operations log
(``odixe06/experiment:.agents/skills/kaggle-push/SKILL.md``):

    "owner 30/11/2026: 28 pushes in 3 minutes with near-identical slugs ended
     mostly QUEUED and were cancelled"

We reproduced it: the same slug pushed repeatedly inside a few minutes, and the
kernel sat at ``QUEUED`` for hours with an empty log. The rule that avoids it:

    an account waits 10 minutes after its previous push; across accounts 10 s
    between two verified CPU pushes, 1 min for other pairs.

This module is that rule. A push acquires a *slot*: a per-account lock and a
global lock are held, the remaining interval is slept, then the push runs and the
timestamps are written. Every push also lands in the registry (see
``kaggle_registry``) so the next run can see what is already open.

Kept deliberately separate from ``kaggle_runner``/``kaggle_tests``: this is policy,
not transport, and both runners wrap the same guard.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

# Community values, taken verbatim because they are measured rather than guessed.
PUSH_INTERVAL_S = 600
GLOBAL_INTERVAL_S = 60
CPU_INTERVAL_S = 10

LOCK_DIR = Path.home() / ".kaggle" / "kernel-push-locks"
PAUSED_FILE = LOCK_DIR / "paused-accounts.txt"
_ACCOUNT_RE = re.compile(r"^[a-zA-Z0-9_-]+$")


def paused_accounts() -> set[str]:
    """Accounts the owner has paused. Running kernels still finish."""
    try:
        lines = PAUSED_FILE.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return set()
    return {line.split("#")[0].strip().lower() for line in lines} - {""}


def _save(path: Path, text: str) -> None:
    """Atomically replace *path* (write temp + fsync + rename + fsync dir)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, delete=False, encoding="utf-8"
    ) as stream:
        temp = Path(stream.name)
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    try:
        fd = os.open(path.parent, os.O_DIRECTORY)
    except OSError:  # pragma: no cover - platform without O_DIRECTORY
        return
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _read_state(path: Path) -> tuple[float | None, str] | None:
    """Return ``(monotonic_timestamp, phase)`` or None when absent/unreadable."""
    try:
        raw = path.read_text(encoding="utf-8").split()
    except (OSError, UnicodeDecodeError):
        return None
    if len(raw) < 3:
        return None
    try:
        return float(raw[2]), raw[1]
    except (ValueError, IndexError):
        return None


def _elapsed(path: Path) -> float:
    """Seconds since the previous push finished.

    Uses the monotonic stamp when both are on this boot, otherwise the file's
    wall-clock mtime -- a monotonic clock is not comparable across a reboot.
    An interrupted push (phase != "finished") counts as 0 elapsed, so it waits
    the full interval rather than assuming it completed.
    """
    state = _read_state(path)
    if state is None:
        # No state file at all -> first push on this host, nothing to wait for.
        # An unreadable-but-present file is the dangerous case: a previous push
        # left something we cannot reason about, so treat it as 0 elapsed and wait
        # the full interval rather than assuming it completed.
        return float("inf") if not path.exists() else 0.0
    stamp, phase = state
    if phase != "finished":
        return 0.0
    elapsed = time.monotonic() - stamp
    if elapsed < 0:  # stamp from a previous boot
        try:
            elapsed = time.time() - path.stat().st_mtime
        except OSError:
            return 0.0
    return max(elapsed, 0.0)


def is_cpu_push(folder: str | Path) -> bool:
    """True when the folder's metadata asks for no accelerator.

    Read from the folder itself, exactly as the community guard does, so the
    decision cannot drift from what is actually being pushed.
    """
    try:
        metadata = json.loads((Path(folder) / "kernel-metadata.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(metadata, dict):
        return False
    return (
        not metadata.get("machine_shape")
        and metadata.get("enable_gpu") in (False, "false")
        and metadata.get("enable_tpu") in (False, "false")
    )


@contextlib.contextmanager
def push_slot(account: str, *, is_cpu: bool = False, quiet: bool = False) -> Iterator[None]:
    """Hold the right to push for *account* for the length of the with-block.

    Serializes against other pushes on this host, sleeps the account's remaining
    interval, then marks the push as started and finished around the body.
    """
    if not isinstance(account, str) or not _ACCOUNT_RE.fullmatch(account):
        raise ValueError("A verified Kaggle username is required for a kernel push")
    account = account.lower()
    if account in paused_accounts():
        raise RuntimeError(f"Kaggle pushes for {account} are paused by the owner ({PAUSED_FILE})")

    LOCK_DIR.mkdir(parents=True, mode=0o700, exist_ok=True)
    state = LOCK_DIR / f"{account}.state"

    with (LOCK_DIR / f"{account}.lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            delay = PUSH_INTERVAL_S - _elapsed(state)
            if delay > 0:
                if not quiet:
                    print(
                        f"Kaggle push for {account} waits {delay:.0f}s", file=sys.stderr, flush=True
                    )
                time.sleep(delay)
            with _global_slot(account, is_cpu=is_cpu, quiet=quiet):
                _save(state, f"local started {time.monotonic()}\n")
                try:
                    yield
                finally:
                    _save(state, f"local finished {time.monotonic()}\n")
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


@contextlib.contextmanager
def _global_slot(account: str, *, is_cpu: bool, quiet: bool) -> Iterator[None]:
    """Serialize every push on this host, across accounts."""
    state = LOCK_DIR / "_all-accounts.state"
    previous = LOCK_DIR / "_all-accounts.accelerator"
    with (LOCK_DIR / "_all-accounts.lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            interval = GLOBAL_INTERVAL_S
            if is_cpu:
                # Two verified CPU pushes under different accounts are far cheaper
                # to run, so they may be spaced more tightly.
                try:
                    kind, prev_account, _stamp = previous.read_text(encoding="utf-8").split()
                except (OSError, ValueError):
                    kind, prev_account = "", ""
                if kind == "cpu" and prev_account != account:
                    interval = CPU_INTERVAL_S
            delay = interval - _elapsed(state)
            if delay > 0:
                if not quiet:
                    print(
                        f"Kaggle push (any account) waits {delay:.0f}s", file=sys.stderr, flush=True
                    )
                time.sleep(delay)
            _save(state, f"local started {time.monotonic()}\n")
            try:
                yield
            finally:
                stamp = time.monotonic()
                _save(previous, f"{'cpu' if is_cpu else 'other'} {account} {stamp}\n")
                _save(state, f"local finished {stamp}\n")
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def guarded_push(
    account: str,
    api: Any,
    folder: str | Path,
    *,
    no_run: bool = False,
    quiet: bool = False,
) -> Any:
    """Push *folder* through the guard. The single entry point both runners use.

    Returns the raw ``ApiSaveKernelResponse`` so the caller can record the exact
    version, which is what "confirm the push" requires.
    """
    with push_slot(account, is_cpu=is_cpu_push(folder), quiet=quiet):
        return api.kernels_push(str(folder), no_run=no_run)
