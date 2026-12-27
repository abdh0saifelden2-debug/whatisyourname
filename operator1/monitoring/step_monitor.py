"""Per-step monitors for the pipeline spine — Qlib's `TimeInspector` idea, made structural.

Why this exists
---------------
The repo-wide review found, repeatedly, the same shape: **something failed and nothing
recorded it.** R18 (translator drops rows at DEBUG), R19 (`dropped_low_score` read by nothing),
R20 (filing rows dropped at DEBUG), R21 (a whole frequency failed and looked healthy), R26 (two
swallowed survival failures), R27 (34 silent swallows in `backtest_runner`). Fixing them one at
a time treats instances; the arrangement they share is the absence of a place to *report to*.

Qlib's arrangement (`qlib/data/dataset/handler.py::_run_proc_l`, read at source) is one loop
that wraps each processor::

    for proc in proc_l:
        if check_for_infer and (not proc.is_for_infer()):
            raise TypeError(...)
        with TimeInspector.logt(f"{proc.__class__.__name__}"):
            if with_fit:
                proc.fit(df)
            df = proc(df)

The idea taken is **one place that sees every step**, with timing, so a failure cannot pass
unobserved. What is *not* taken: Qlib has no per-step failure record, because its processors
raise and its callers decide. Ours must record as well as raise, because the pipeline is
long-running and a crash at step 12 should say which steps 1-11 did.

Three pillars, sized to this pipeline
-------------------------------------
* **steps** — per step: name, duration, ok/failed/tolerated, subsystem, exception type.
  This is the record R21 needed (`failed_steps`) and R19 needed (`dropped_low_score`).
* **metrics** — counters (`steps_run`, `steps_failed`, `steps_tolerated`, `steps_degraded`) in
  a flat dict, so they can be handed to the existing metric registry without a new dependency.
* **log** — one WARNING per failure naming the step and its subsystem; DEBUG for a step skipped
  because it was in the caller's `tolerate` set.

Design notes
------------
A monitor is a **plain object with methods**, not a base class to subclass, so the spine can
accept anything matching the shape (including a no-op default). That keeps `run_steps` usable
from a test with no monitor at all.

`subsystem` comes from the exception's own attribute when the class declares one
(`operator1.errors.Operator1Error.subsystem`), else ``"unknown"``. It is never parsed out of the
message: string-matching for structure is the defect R13/R14 recorded.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Container
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "NullMonitor",
    "SiteRecorder",
    "StepMonitor",
    "StepRecord",
    "StepRun",
]

logger = logging.getLogger(__name__)


@dataclass
class StepRecord:
    """One step's outcome. The unit every later question about a run is answered from."""

    name: str
    ok: bool = True
    tolerated: bool = False
    #: Seconds spent inside `apply`. `None` for a step skipped without running.
    duration: float | None = None
    #: `Operator1Error.subsystem` when the step declared one, else "unknown".
    subsystem: str = ""
    #: Exception class name only — not the message. The message can carry a URL or a value;
    #: the class is what a monitor groups by.
    error_type: str = ""
    #: Declared-but-unsupplied inputs (`degrades_without`), so "ran with less than its full
    #: input" is visible in the same record as "failed".
    degraded: list[str] = field(default_factory=list)
    #: Declared-but-unsupplied I/O seams (`io_args`) — a step that FETCHED during this run.
    fetched: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "ok": self.ok,
            "tolerated": self.tolerated,
            "duration": None if self.duration is None else round(self.duration, 4),
            "subsystem": self.subsystem,
            "error_type": self.error_type,
            "degraded": list(self.degraded),
            "fetched": list(self.fetched),
        }


@dataclass
class StepRun:
    """The whole pass: per-step records plus flat counters."""

    steps: list[StepRecord] = field(default_factory=list)
    started: float = 0.0
    finished: float = 0.0

    @property
    def elapsed(self) -> float:
        return max(0.0, self.finished - self.started)

    def counters(self) -> dict[str, int]:
        """Metrics, flat, so they can go to the existing registry unchanged."""
        return {
            "steps_run": len(self.steps),
            "steps_failed": sum(1 for s in self.steps if not s.ok),
            "steps_tolerated": sum(1 for s in self.steps if s.tolerated),
            "steps_degraded": sum(1 for s in self.steps if s.degraded),
            "steps_fetched": sum(1 for s in self.steps if s.fetched),
        }

    def failures(self) -> list[StepRecord]:
        return [s for s in self.steps if not s.ok]

    def summary(self) -> str:
        c = self.counters()
        return (
            f"{c['steps_run']} steps in {self.elapsed:.2f}s: "
            f"{c['steps_failed']} failed, {c['steps_tolerated']} tolerated, "
            f"{c['steps_degraded']} degraded, {c['steps_fetched']} fetched"
        )


class StepMonitor:
    """Records every step of a pass. Pass one to `run_steps(monitor=...)`.

    Falsified-by-design: `record()` is the only way a step reaches the run, and the spine calls
    it for every step in a `finally`, so a step cannot be omitted from the record by an early
    raise.
    """

    def __init__(self) -> None:
        self.run = StepRun()

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> None:
        self.run.started = time.perf_counter()

    def finish(self) -> None:
        self.run.finished = time.perf_counter()

    # -- one step ----------------------------------------------------------
    def record(self, record: StepRecord) -> None:
        self.run.steps.append(record)

    # -- convenience -------------------------------------------------------
    def as_dict(self) -> dict[str, Any]:
        """Everything the spine returns under `results["monitor"]`."""
        return {
            "steps": [s.as_dict() for s in self.run.steps],
            "elapsed": round(self.run.elapsed, 4),
            "counters": self.run.counters(),
            "summary": self.run.summary(),
        }


class NullMonitor(StepMonitor):
    """The default monitor: it RECORDS, but emits no log lines of its own.

    It deliberately does **not** discard. An earlier version overrode `record()` to return
    None, which made `results["monitor"]["counters"]["steps_run"]` report 0 for the default
    path while an opted-in `StepMonitor` reported the truth — two behaviours behind one code
    path, and the quiet one was the default. The spine always returns
    `results["monitor"]`, so it must always mean something.

    The difference from `StepMonitor` is only that failures are logged by the spine's
    `log_failure`, not by the monitor; there is no second, quieter record.
    """


def subsystem_of(exc: BaseException) -> str:
    """The exception's declared subsystem, or "unknown".

    Reads the class attribute `operator1.errors.Operator1Error` establishes. Never parses the
    message: that is the R13/R14 defect (substring checks standing in for structure).
    """
    return getattr(type(exc), "subsystem", "unknown")


def error_type_of(exc: BaseException) -> str:
    """The exception's class name, for grouping. Deliberately not the message."""
    return type(exc).__name__


def log_failure(record: StepRecord) -> None:
    """One WARNING per failed step, naming the step and its subsystem.

    A tolerated failure is logged at DEBUG: the caller said it is expected, so it must not
    shout, but it must also not vanish (rule 9: a skip is a hole).
    """
    if record.ok:
        return
    level = logging.DEBUG if record.tolerated else logging.WARNING
    logger.log(
        level,
        "step %r FAILED (%s, %s) after %s%s",
        record.name,
        record.error_type,
        record.subsystem,
        f"{record.duration:.3f}s" if record.duration is not None else "?",
        " — tolerated by caller" if record.tolerated else "",
    )


class SiteRecorder:
    """Collects step outcomes for call sites that are NOT driven by `run_steps`.

    Why this exists: `main.py` calls the 17 pipeline steps **by hand** at 18 sites (measured:
    order is exactly `MAIN_PIPELINE_ORDER`), so a `StepMonitor` is never constructed in
    production and `_report_run_outcome(step_health=...)` was always called without it -- the
    `## Step health` section could only ever print "Not recorded". This recorder lets those
    existing sites publish what happened **without** changing their call shape, their `except`
    semantics, or the order they run in.

    It is deliberately not a `StepMonitor` subclass: a `StepMonitor` is driven by the spine
    (`run_steps` calls `record()` with a fully-populated `StepRecord`), whereas here the site
    reports only what it knows -- name, outcome, exception. Both produce the same
    `as_dict()` shape, so `_report_run_outcome` cannot tell them apart, which is the point.

    Usage at a hand-written site (additive only)::

        try:
            cache = compute_x(cache)
            _STEP_SITES.record("compute_x", ok=True)
        except Exception as exc:
            _STEP_SITES.record("compute_x", ok=False, exc=exc)
            logger.debug("X skipped: %s", exc)

    The `record` calls are pure accounting: they never raise (a recorder that can break a run is
    worse than no recorder), and they never swallow the exception they are given.
    """

    def __init__(self, tolerated: Container[str] | None = None) -> None:
        #: Steps whose failure the pipeline tolerates -- the same declared set the spine uses,
        #: so a failure recorded here is classified exactly as `run_steps(tolerate=...)` would.
        self._tolerated = set(tolerated or ())
        self.run = StepRun()

    def start(self) -> None:
        self.run.started = time.perf_counter()

    def finish(self) -> None:
        self.run.finished = time.perf_counter()

    def record(
        self,
        name: str,
        *,
        ok: bool = True,
        exc: BaseException | None = None,
        duration: float | None = None,
    ) -> None:
        """Attach one site's outcome. Never raises: a recorder must not break the run it reports on."""
        try:
            # Coerce at intake, not at render: `StepRecord.as_dict()` calls `round(duration)`, so a
            # non-numeric duration would raise there -- outside this method's guard, and inside
            # the report path. The recorder's whole contract is that it cannot break the run, so
            # an unusable duration becomes None here.
            _duration = duration
            if _duration is not None and not isinstance(_duration, (int, float)):
                _duration = None
            rec = StepRecord(
                name=str(name),
                ok=bool(ok),
                # A site only reports a failure for a step the pipeline already declared
                # tolerable, so classification comes from the declared set -- not from the site's
                # own opinion, which is what produced 18 hand-written decisions before this.
                tolerated=(not ok) and name in self._tolerated,
                duration=float(_duration) if _duration is not None else None,
                subsystem=subsystem_of(exc) if exc is not None else "",
                error_type=error_type_of(exc) if exc is not None else "",
            )
            self.run.steps.append(rec)
            if exc is not None:
                log_failure(rec)
        except Exception:  # pragma: no cover - accounting must never propagate
            logger.debug("SiteRecorder.record failed for step %r", name, exc_info=True)

    def as_dict(self) -> dict[str, Any]:
        """Same shape as `StepMonitor.as_dict()`, so the manifest cannot tell them apart."""
        return {
            "steps": [s.as_dict() for s in self.run.steps],
            "elapsed": round(self.run.elapsed, 4),
            "counters": self.run.counters(),
            "summary": self.run.summary(),
        }
