"""Start, stop and observe a pipeline run without owning its lifetime.

The dashboard must survive the pipeline, and the pipeline must survive the
dashboard.  The only way to get both is to make the process relationship
one-directional: the dashboard spawns the pipeline in its own session and
then never touches it again, reading progress from
:mod:`operator1.monitoring.stage_events` instead of from a pipe.

Why not ``asyncio.create_subprocess_exec`` in the UI handler: the stdout
pipe is only drained while the browser session is alive.  Refresh the page
and the reader stops, the 64 KiB pipe buffer fills, and the pipeline blocks
on ``write()`` forever -- which looks exactly like a crash.

``start_new_session=True`` (``setsid`` on POSIX) is what makes the child
survive Ctrl+C on the dashboard terminal and ``systemctl restart`` of the
dashboard unit.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import time
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from operator1.monitoring import stage_events as telemetry

#: Repository root (``operator1/monitoring/run_control.py`` -> repo root).
REPO_ROOT = Path(__file__).resolve().parents[2]

#: Children spawned by this process.  Kept only so ``status()`` can reap
#: them; telemetry, not this list, is the source of truth.  A dashboard
#: restart loses the list, and the children are reaped by init instead.
_spawned: list[subprocess.Popen] = []


def _reap() -> None:
    for proc in list(_spawned):
        if proc.poll() is not None:
            _spawned.remove(proc)


def _safe_id(run_id: str) -> str:
    keep = [c if (c.isalnum() or c in "-_.") else "_" for c in run_id]
    return "".join(keep)[:80] or "run"


def _age(seconds: Any) -> float | None:
    return None if seconds is None else round(float(seconds), 1)


def format_elapsed(seconds: float | None) -> str:
    """Human-readable duration for the UI (``1h 04m``, ``12m 30s``, ``8s``)."""
    if seconds is None:
        return "--"
    total = int(max(0, seconds))
    if total >= 3600:
        return f"{total // 3600}h {(total % 3600) // 60:02d}m"
    if total >= 60:
        return f"{total // 60}m {total % 60:02d}s"
    return f"{total}s"


def start_run(
    cmd: Iterable[str],
    *,
    run_id: str,
    company: str = "",
    market: str = "",
    cwd: str | Path | None = None,
) -> dict[str, Any]:
    """Spawn *cmd* fully detached.  Returns immediately.

    The returned dict is UI-friendly: ``{"ok": True, "pid": ..., "log_path": ...}``
    or ``{"ok": False, "reason": "already_running", "pid": ...}``.
    """
    current = telemetry.read_current()
    if telemetry.run_active(current):
        return {
            "ok": False,
            "reason": "already_running",
            "pid": current.get("pid"),
            "run_id": current.get("run_id"),
        }

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = telemetry.state_dir() / f"run_{_safe_id(run_id)}_{stamp}.log"
    # Deliberately not a context manager: the descriptor is handed to the child
    # process as its stdout, and the parent closes it in `finally` once the spawn
    # outcome is known. A `with` block would close it before the child inherits.
    log_file = open(log_path, "wb")  # noqa: SIM115

    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"

    try:
        proc = subprocess.Popen(
            list(cmd),
            cwd=str(cwd or REPO_ROOT),
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
            env=env,
        )
    except Exception as exc:  # pragma: no cover - spawn failures are environmental
        log_file.close()
        return {"ok": False, "reason": "spawn_failed", "error": f"{type(exc).__name__}: {exc}"}
    finally:
        # The child owns the descriptor now; the parent must not keep it open
        # or the log file never flushes on some filesystems.
        if not log_file.closed:
            log_file.close()

    telemetry.emit(
        "run_start",
        run_id=run_id,
        company=company,
        market=market,
        pid=proc.pid,
        log_path=str(log_path),
    )
    _spawned.append(proc)
    return {
        "ok": True,
        "pid": proc.pid,
        "run_id": run_id,
        "log_path": str(log_path),
    }


def stop_run(grace_s: float = 5.0) -> dict[str, Any]:
    """Terminate the recorded run: SIGTERM, wait, SIGKILL.

    Refuses to signal anything that is not the run recorded in
    ``current.json`` with ``status == "running"``.  A recycled pid can
    still slip through; that is why the caller must come from the
    dashboard's own Stop button, not an external tool.
    """
    current = telemetry.read_current()
    if current.get("status") != "running":
        return {"ok": False, "reason": "not_running"}
    pid = current.get("pid")
    if not telemetry.is_pid_alive(pid):
        telemetry.emit("run_failed", message="process already gone")
        return {"ok": False, "reason": "already_dead", "pid": pid}

    pid_int = int(pid)

    def _signal(sig: int) -> None:
        # Only signal the process group when the recorded pid really is its
        # leader (``start_new_session=True`` guarantees that for runs spawned
        # here).  A run started from a normal shell shares the shell's group;
        # killpg(pid) would then either fail or hit an unrelated group.
        try:
            is_leader = os.getpgid(pid_int) == pid_int
        except OSError:
            is_leader = False
        if is_leader:
            try:
                os.killpg(pid_int, sig)
                return
            except OSError:
                # INTENTIONAL: the leader process is already gone, which is the goal of a stop
                # request.
                pass
        os.kill(pid_int, sig)

    try:
        _signal(signal.SIGTERM)
    except OSError as exc:
        return {"ok": False, "reason": f"signal_failed: {exc}"}

    deadline = time.time() + max(0.0, grace_s)
    while time.time() < deadline:
        if not telemetry.is_pid_alive(pid_int):
            break
        time.sleep(0.2)
    else:
        with contextlib.suppress(OSError):
            _signal(signal.SIGKILL)

    telemetry.emit("run_failed", message="stopped by user")
    return {"ok": True, "pid": pid_int}


def status(include_events: bool = True) -> dict[str, Any]:
    """Merge telemetry into a single dict the UI can render.

    States: ``idle`` (nothing recorded), ``running``, ``stale`` (recorded
    as running but the pid is gone), ``done``, ``failed``.

    ``include_events=False`` skips the events.jsonl read for callers that
    only need the status line (banner, status bar).
    """
    _reap()
    current = telemetry.read_current()
    if not current:
        return {
            "state": "idle",
            "events": [],
            "elapsed_s": None,
            "stage_age_s": None,
            "heartbeat_age_s": None,
        }

    raw = current.get("status") or "idle"
    alive = telemetry.run_active(current)
    if raw == "running":
        state = "running" if alive else "stale"
    elif raw in ("done", "failed"):
        state = raw
    else:
        state = "idle"

    return {
        "state": state,
        "raw_status": raw,
        "pid": current.get("pid"),
        "pid_alive": alive,
        "run_id": current.get("run_id", ""),
        "company": current.get("company", ""),
        "market": current.get("market", ""),
        "stage": current.get("stage", ""),
        "stage_label": current.get("stage_label", ""),
        "index": current.get("index"),
        "total": current.get("total"),
        "elapsed_s": _age(telemetry.elapsed_seconds(current)),
        "stage_age_s": _age(telemetry.stage_age_seconds(current)),
        "heartbeat_age_s": _age(telemetry.seconds_since_update(current)),
        "last_error": current.get("last_error"),
        "updated_at": current.get("updated_at"),
        "log_path": current.get("log_path", ""),
        "events": telemetry.read_events(12) if include_events else [],
    }


def progress_fraction(st: dict[str, Any]) -> float | None:
    """0..1 for the progress bar, or ``None`` when no honest number exists.

    Two scales exist and must never be mixed: ``Step n/8`` before the
    staged runner starts, and ``n/total`` for sub-stages.  The caller
    decides how to label which scale it is showing.
    """
    index, total = st.get("index"), st.get("total")
    if isinstance(index, int) and isinstance(total, int) and total > 0:
        return max(0.0, min(1.0, index / total))
    stage = str(st.get("stage") or "")
    if stage.startswith("Step "):
        try:
            return max(0.0, min(1.0, int(stage.split()[1]) / 8))
        except (IndexError, ValueError):
            return None
    return None
