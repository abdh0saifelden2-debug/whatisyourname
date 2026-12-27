"""File-based run telemetry shared by the pipeline and the dashboard.

The dashboard must survive the pipeline.  That is only possible if the
dashboard never owns the pipeline process and never depends on an
in-memory handle.  Both sides therefore communicate through two small
files under ``cache/run_state/``:

``current.json``
    A single object describing the live run (status, current sub-stage,
    index/total, pid, timestamps).  Replaced atomically, so a reader can
    never see a half-written document.

``events.jsonl``
    Append-only history, one JSON object per line.  Used by the
    dashboard for the stage timeline and by post-mortems.

Writers
-------
``install()`` attaches :class:`ProgressHandler` to the root logger.  The
handler recognises the log lines the pipeline already emits
(``Step 4: ...``, ``[12/46] Running sub-stage 7.5.1``,
``Sub-stage 7.5.1 completed in 42.3s``) and updates the state files.
No pipeline code has to call anything: wire it once in the entry point.

Entry points should also call :func:`emit` with ``run_start`` /
``run_done`` / ``run_failed`` so the dashboard can distinguish "no run
yet" from "run finished" and can show the correct process id.

``current.json`` also carries ``stage_started_at`` (set on every
``step_start`` / ``substage_start``) so a reader can tell a genuinely
long sub-stage from a hung one without guessing from ``updated_at``.

A heartbeat thread, started by :func:`install`, refreshes ``updated_at``
every 10 s while a run is active.  It proves the writer process is alive;
stage progress is proved by ``stage`` / ``index`` changing.

Readers
-------
:func:`read_current`, :func:`read_events` and :func:`tail_log` are
read-only, allocation-light and safe to call once per second from a UI
timer.  They never raise: a missing or corrupt file yields an empty
result instead of breaking the dashboard.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import Any

try:  # pragma: no cover - Windows fallback
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_DEFAULT_STATE_DIR = Path("cache") / "run_state"
_DEFAULT_LOG_FILE = Path("cache") / "pipeline_run.md"

#: Events older than this are irrelevant to the live view; the dashboard
#: only asks for the last few dozen anyway.
_MAX_EVENT_BYTES = 5 * 1024 * 1024


def state_dir() -> Path:
    """Return (and create) the telemetry directory."""
    path = Path(os.environ.get("OP1_RUN_STATE_DIR", _DEFAULT_STATE_DIR))
    path.mkdir(parents=True, exist_ok=True)
    return path


def log_file() -> Path:
    """Return the pipeline log path used by ``main.py``."""
    return Path(os.environ.get("OP1_LOG_FILE", _DEFAULT_LOG_FILE))


def _current_path() -> Path:
    return state_dir() / "current.json"


def _events_path() -> Path:
    return state_dir() / "events.jsonl"


def _lock_path() -> Path:
    return state_dir() / ".lock"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def enabled() -> bool:
    """False when ``OP1_TELEMETRY=0``; lets tests import entry points safely."""
    return os.environ.get("OP1_TELEMETRY", "1").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }


# ---------------------------------------------------------------------------
# Locking / atomic IO
# ---------------------------------------------------------------------------


@contextmanager
def _locked() -> Iterator[None]:
    """Serialise read-modify-write across processes.

    ``fcntl.flock`` is advisory but every writer in this project goes
    through this module, so it is sufficient.  On platforms without
    ``fcntl`` the lock degrades to a no-op; the atomic replace below
    still prevents torn reads.
    """
    if fcntl is None:  # pragma: no cover
        yield
        return

    path = _lock_path()
    with open(path, "a+") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            yield
        finally:
            with suppress(OSError):
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _read_current_unlocked() -> dict[str, Any]:
    path = _current_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_current_unlocked(
    patch: dict[str, Any],
    reset_keys: tuple[str, ...] = (),
) -> dict[str, Any]:
    current = _read_current_unlocked()
    # ``run_start`` must be able to clear values from the previous run;
    # the ``is not None`` filter that used to live here silently ignored
    # the explicit ``stage_started_at=None`` written when a sub-stage ends.
    for key in reset_keys:
        current[key] = None
    current.update(patch)
    current["updated_at"] = _now()

    path = _current_path()
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(current, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(tmp, path)
    return current


# ---------------------------------------------------------------------------
# Public writer API
# ---------------------------------------------------------------------------


def emit(event: str, **fields: Any) -> None:
    """Record one telemetry event and refresh ``current.json``.

    Never raises: telemetry must not be able to break a pipeline run.
    Recognised events and their effect on ``current.json``:

    ``run_start``       status=running, resets stage/index, sets started_at
    ``step_start``      stage="Step N", stage_label=<text>
    ``substage_start``  stage=<id>, index/total, stage_label=<text>
    ``substage_done``   last_event, elapsed
    ``substage_failed`` last_event, status stays running (the runner decides)
    ``run_done``        status=done, finished_at
    ``run_failed``      status=failed, finished_at
    """
    if not enabled():
        return
    try:
        stamp = _now()
        record = {"ts": stamp, "event": event, **fields}

        with _locked():
            with open(_events_path(), "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")

            # Read the live state once: the `kaggle_log_line` branch below needs
            # the current `log_path` to append to.  `current` was previously
            # undefined here (it only existed as a local inside
            # `_write_current_unlocked`), so every kaggle_log_line raised
            # NameError inside the swallowing `except` and remote Kaggle log
            # lines were silently dropped.
            current = _read_current_unlocked()
            patch: dict[str, Any] = {"last_event": event, "last_message": fields.get("message", "")}
            reset: tuple[str, ...] = ()

            if event == "run_start":
                reset = (
                    "index",
                    "total",
                    "elapsed",
                    "last_error",
                    "finished_at",
                    "stage_started_at",
                )
                patch.update(
                    status="running",
                    started_at=fields.get("started_at", stamp),
                    finished_at=None,
                    stage="",
                    stage_label="starting",
                    index=0,
                    total=fields.get("total"),
                )
            elif event == "step_start":
                patch.update(
                    status="running",
                    stage=f"Step {fields.get('step', '')}",
                    stage_started_at=stamp,
                )
                if fields.get("label"):
                    patch["stage_label"] = fields["label"]
            elif event == "substage_start":
                patch.update(
                    status="running",
                    stage=fields.get("stage", ""),
                    stage_started_at=stamp,
                )
                if fields.get("index") is not None:
                    patch["index"] = fields["index"]
                if fields.get("total") is not None:
                    patch["total"] = fields["total"]
                if fields.get("label"):
                    patch["stage_label"] = fields["label"]
            elif event in ("substage_done", "substage_skipped"):
                patch["stage_started_at"] = None
                if fields.get("stage"):
                    patch["stage"] = fields["stage"]
                if fields.get("elapsed") is not None:
                    patch["elapsed"] = fields["elapsed"]
            elif event == "substage_failed":
                patch["last_error"] = fields.get("message", "")
            elif event == "kaggle_log_line":
                # Append log line to the log file for dashboard streaming
                if fields.get("message"):
                    log_path = current.get("log_path", "")
                    if log_path:
                        try:
                            with open(log_path, "a", encoding="utf-8") as lf:
                                lf.write(fields["message"] + chr(10))
                        except Exception:
                            # INTENTIONAL: best-effort append into the log file, and this module IS
                            # the logging handler: calling logger here would recurse.
                            pass  # best-effort stream append. This module IS the log handler, so a
                            # logger call here would recurse into this handler.
            elif event == "run_done":
                patch.update(
                    status="done",
                    finished_at=stamp,
                    stage_label="complete",
                    stage_started_at=None,
                    last_error=None,
                )
            elif event == "run_failed":
                patch.update(
                    status="failed",
                    finished_at=stamp,
                    stage_label="failed",
                    stage_started_at=None,
                    last_error=fields.get("message", ""),
                )

            for key in ("pid", "run_id", "company", "market", "log_path"):
                if fields.get(key) is not None:
                    patch[key] = fields[key]

            _write_current_unlocked(patch, reset_keys=reset)

        _rotate_events_if_needed()
    except Exception:  # pragma: no cover - telemetry is best effort
        return


def _rotate_events_if_needed() -> None:
    """Keep ``events.jsonl`` bounded without losing the recent tail."""
    path = _events_path()
    try:
        if path.stat().st_size <= _MAX_EVENT_BYTES:
            return
        raw = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        keep = raw[-2000:]
        tmp = path.with_suffix(".jsonl.tmp")
        tmp.write_text("\n".join(keep) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        return


# ---------------------------------------------------------------------------
# Public reader API
# ---------------------------------------------------------------------------


def read_current() -> dict[str, Any]:
    """Return the live run state, or ``{}`` when nothing has run yet."""
    try:
        return _read_current_unlocked()
    except Exception:  # pragma: no cover
        return {}


def read_events(limit: int = 40) -> list[dict[str, Any]]:
    """Return the last *limit* events, oldest first."""
    path = _events_path()
    if not path.exists():
        return []
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            # Read a bounded tail; events are small, 256 KiB is plenty.
            start = max(0, size - 256 * 1024)
            handle.seek(start)
            raw = handle.read().decode("utf-8", errors="ignore")
    except OSError:
        return []

    lines = [line for line in raw.splitlines() if line.strip()]
    if start > 0 and lines:
        lines = lines[1:]  # first line is probably truncated

    events: list[dict[str, Any]] = []
    for line in lines[-limit:]:
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            # INTENTIONAL: a torn/malformed JSONL line is skipped so the dashboard
            # stays readable. This module cannot log the skip: it IS the logging
            # handler, so a logger call would recurse into this handler.
            continue
    return events


def tail_log(max_lines: int = 200, max_bytes: int = 32 * 1024) -> list[str]:
    """Return the last *max_lines* lines of the pipeline log.

    The default byte window is deliberately small: the dashboard polls
    this once per second, and a 256 KiB read every second is wasteful on
    a low-spec machine.
    """
    path = log_file()
    if not path.exists():
        return []
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            start = max(0, size - max_bytes)
            handle.seek(start)
            raw = handle.read().decode("utf-8", errors="ignore")
    except OSError:
        return []
    return raw.splitlines()[-max_lines:]


def is_pid_alive(pid: Any) -> bool:
    """True when *pid* exists and is not a zombie.

    ``kill(pid, 0)`` succeeds for zombies.  A finished child that has not
    been reaped yet would therefore look alive forever and the run would
    never leave "running".  /proc is Linux-specific; where it is missing
    the kill() answer is the best available.
    """
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return False
    if pid_int <= 0:
        return False
    try:
        os.kill(pid_int, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False

    try:
        stat = Path(f"/proc/{pid_int}/stat").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return True
    try:
        state = stat.rsplit(")", 1)[1].split()[0]
    except (IndexError, ValueError):
        return True
    return state != "Z"


def run_active(current: dict[str, Any] | None = None) -> bool:
    """True when the recorded run is running and its process still exists.

    A stale ``status`` with a dead pid is reported as inactive, so a
    crashed run never leaves the dashboard spinning forever.
    """
    current = current if current is not None else read_current()
    if current.get("status") != "running":
        return False
    pid = current.get("pid")
    if pid is None:
        return True  # explicit telemetry without a pid (e.g. tests)
    return is_pid_alive(pid)


def seconds_since_update(current: dict[str, Any] | None = None) -> float | None:
    """Age of the last telemetry write, in seconds."""
    current = current if current is not None else read_current()
    stamp = current.get("updated_at")
    if not stamp:
        return None
    try:
        then = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    return max(0.0, time.time() - then.timestamp())


def elapsed_seconds(current: dict[str, Any] | None = None) -> float | None:
    """Seconds since the run started, frozen once the run ended.

    Using ``now - started_at`` after completion makes a finished 10-minute
    run report a larger and larger duration every time the dashboard polls.
    When ``finished_at`` exists it is the end of the interval; for a stale
    run (pid gone, no finished_at) the last telemetry write is the best
    available end.
    """
    current = current if current is not None else read_current()
    stamp = current.get("started_at")
    if not stamp:
        return None
    try:
        start_ts = datetime.fromisoformat(stamp).timestamp()
    except (ValueError, TypeError):
        return None

    status = current.get("status")
    end_stamp = current.get("finished_at")
    if not end_stamp and status != "running":
        end_stamp = current.get("updated_at")
    if end_stamp and status != "running":
        try:
            end_ts = datetime.fromisoformat(end_stamp).timestamp()
        except (ValueError, TypeError):
            end_ts = time.time()
    else:
        end_ts = time.time()
    return max(0.0, end_ts - start_ts)


def stage_age_seconds(current: dict[str, Any] | None = None) -> float | None:
    """How long the current step/sub-stage has been running, in seconds.

    ``None`` when no stage is active or the timestamp is missing.  This is
    what tells a long model apart from a hung one; ``updated_at`` cannot,
    because the heartbeat refreshes it every 10 s.
    """
    current = current if current is not None else read_current()
    stamp = current.get("stage_started_at")
    if not stamp:
        return None
    try:
        then = datetime.fromisoformat(stamp)
    except (ValueError, TypeError):
        return None
    return max(0.0, time.time() - then.timestamp())


def heartbeat() -> None:
    """Refresh ``updated_at`` without appending an event.

    Called by the installer's daemon thread.  Kept separate from
    :func:`emit` so a heartbeat never pollutes ``events.jsonl``.
    """
    if not enabled():
        return
    try:
        with _locked():
            current = _read_current_unlocked()
            if current.get("status") != "running":
                return
            _write_current_unlocked({})
    except Exception:  # pragma: no cover - best effort
        return


# ---------------------------------------------------------------------------
# Logging bridge
# ---------------------------------------------------------------------------

_SUBSTAGE_START = re.compile(r"\[(\d+)/(\d+)\]\s+Running sub-stage\s+([\w.]+)")
_SUBSTAGE_DONE = re.compile(r"Sub-stage\s+([\w.]+)\s+completed in\s+([\d.]+)s")
_SUBSTAGE_FAIL = re.compile(
    r"(?:CRITICAL\s+)?[Ss]ub-stage\s+([\w.]+)\s+(?:FAILED|failed|timed out)"
)
_CRITICAL_TIMEOUT = re.compile(r"CRITICAL timeout: Sub-stage\s+([\w.]+)")
_STEP = re.compile(r"Step\s+(\d+[a-z]?):\s*(.+)")
_STAGE1 = re.compile(r"STAGE 1:\s.*\(substage=([\w.]+)\)")
_STAGE1_CHECKPOINT = re.compile(r"Checkpoint\s+(1\.[0-9a-b]+)\s+saved")
_PIPELINE_COMPLETE = re.compile(r"PIPELINE COMPLETE")


class ProgressHandler(logging.Handler):
    """Translate pipeline log lines into telemetry events.

    This is deliberately a log handler rather than calls sprinkled
    through the pipeline: one ``install()`` covers every step and every
    sub-stage, including code paths added later, and it cannot change
    control flow.
    """

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover
            return

        try:
            match = _SUBSTAGE_START.search(message)
            if match:
                emit(
                    "substage_start",
                    stage=match.group(3),
                    index=int(match.group(1)),
                    total=int(match.group(2)),
                    message=message,
                )
                return

            match = _SUBSTAGE_DONE.search(message)
            if match:
                emit(
                    "substage_done",
                    stage=match.group(1),
                    elapsed=float(match.group(2)),
                    message=message,
                )
                return

            match = _CRITICAL_TIMEOUT.search(message)
            if match:
                emit("substage_failed", stage=match.group(1), message=message)
                return

            match = _SUBSTAGE_FAIL.search(message)
            if match:
                emit("substage_failed", stage=match.group(1), message=message)
                return

            match = _STEP.search(message)
            if match:
                emit("step_start", step=match.group(1), label=match.group(2), message=message)
                return

            match = _STAGE1.search(message)
            if match:
                emit("substage_start", stage=match.group(1), message=message)
                return

            match = _STAGE1_CHECKPOINT.search(message)
            if match:
                emit("substage_done", stage=match.group(1), message=message)
                return

            if _PIPELINE_COMPLETE.search(message):
                emit("run_done", message=message)
        except Exception:  # pragma: no cover - never break logging
            return


# ---------------------------------------------------------------------------
# Heartbeat thread
# ---------------------------------------------------------------------------

_HEARTBEAT_INTERVAL_S = 10.0
_heartbeat_thread: threading.Thread | None = None
_heartbeat_guard = threading.Lock()


def _heartbeat_loop() -> None:
    while True:
        time.sleep(_HEARTBEAT_INTERVAL_S)
        with contextlib.suppress(Exception):  # pragma: no cover
            heartbeat()


def start_heartbeat() -> None:
    """Start the daemon heartbeat once per process."""
    global _heartbeat_thread
    with _heartbeat_guard:
        if _heartbeat_thread is not None and _heartbeat_thread.is_alive():
            return
        thread = threading.Thread(
            target=_heartbeat_loop,
            name="op1-telemetry-heartbeat",
            daemon=True,
        )
        thread.start()
        _heartbeat_thread = thread


def install(level: int = logging.INFO) -> ProgressHandler:
    """Attach :class:`ProgressHandler` to the root logger (idempotent)."""
    if not enabled():
        return ProgressHandler(level=level)
    root = logging.getLogger()
    for handler in root.handlers:
        if isinstance(handler, ProgressHandler):
            start_heartbeat()
            return handler
    handler = ProgressHandler(level=level)
    root.addHandler(handler)
    start_heartbeat()
    return handler
