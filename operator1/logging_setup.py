"""Single logging configuration for the whole project.

Before this module the pipeline configured logging in 13 places across 9 files,
in three different formats. Because every entry point called
``logging.basicConfig`` itself, the log format depended on *which script you
launched* -- the backtest runners and ``health_check.py`` produced
differently-shaped lines from the same pipeline.

Everything now goes through :func:`setup_logging`, which reads the level from
``config/global_config.yml`` (``log_level``) and applies one of three named
styles. The styles are named rather than free-form so the formats stay
consistent; callers pick a style, not a format string.

Why changing the format is safe here: nothing parses formatted log output.

* ``operator1.monitoring.stage_events.ProgressHandler`` reads
  ``record.getMessage()`` -- the raw message with ``%``-args applied, before any
  formatter runs -- so it is independent of the format string.
* ``operator1.monitoring.kaggle_runner._parse_log_line`` uses ``re.search()``
  rather than ``re.match()``, so it tolerates any prefix.
* ``operator1.monitoring.run_control`` captures raw stdout to a file and never
  parses it.

``install_traceback_hook`` is optional and separately callable for entry points
that want uncaught exceptions formatted and captured.
"""

from __future__ import annotations

import contextlib
import logging
import re
import sys
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any, TextIO

# The three formats in use before this module existed, preserved verbatim so
# callers keep their current output rather than being silently restyled.
STYLES: dict[str, dict[str, str | None]] = {
    # Default for the pipeline and the backtest runners.
    "default": {
        "format": "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        "datefmt": "%H:%M:%S",
    },
    # Compact form used by the standalone CLI commands (health_check,
    # score_runs) where the timestamp is noise.
    "compact": {
        "format": "%(levelname)s %(name)s: %(message)s",
        "datefmt": None,
    },
}

DEFAULT_STYLE = "default"


def _level_from_config(default: int = logging.INFO) -> int:
    """Read ``log_level`` from global_config.yml, falling back to *default*.

    A missing or unrecognised value must not break startup, so this never
    raises; it returns the default and lets the caller log normally.
    """
    try:
        from operator1.config_loader import load_config

        raw = load_config("global_config").get("log_level")
    except Exception:
        return default
    if raw is None:
        return default
    if isinstance(raw, int):
        return raw
    level = logging.getLevelName(str(raw).strip().upper())
    return level if isinstance(level, int) else default


def setup_logging(
    *,
    level: int | str | None = None,
    style: str = DEFAULT_STYLE,
    stream: TextIO | None = None,
    force: bool = False,
) -> logging.Logger:
    """Configure the root logger once and return it.

    Idempotent: calling twice does not duplicate handlers. Pass ``force=True``
    to replace handlers that something else already installed.

    Parameters
    ----------
    level:
        Explicit level. When omitted, ``log_level`` from global_config.yml is
        used (defaulting to INFO).
    style:
        One of :data:`STYLES`. An unknown name falls back to ``"default"``
        rather than raising, because logging must never be the reason a run
        fails.
    stream:
        Destination for the console handler. Defaults to stdout, which keeps
        output visible when a launcher redirects stdout+stderr together.
    force:
        Remove existing handlers first.
    """
    root = logging.getLogger()

    if force:
        # Remove only the handler this module installs. A caller may have added
        # its own handlers (main.py attaches a markdown file handler for the
        # pipeline run log); deleting those would silently stop that output.
        for handler in list(root.handlers):
            if getattr(handler, "_op1_console", False):
                root.removeHandler(handler)
                root._op1_configured = False  # type: ignore[attr-defined]

    # Already configured by an earlier call in this process -> leave it alone.
    if getattr(root, "_op1_configured", False):
        return root

    if isinstance(level, str):
        resolved = logging.getLevelName(level.strip().upper())
        resolved = resolved if isinstance(resolved, int) else logging.INFO
    elif isinstance(level, int):
        resolved = level
    else:
        resolved = _level_from_config()

    spec = STYLES.get(style, STYLES[DEFAULT_STYLE])
    formatter = logging.Formatter(
        str(spec["format"]),
        datefmt=spec["datefmt"] or None,  # type: ignore[arg-type]
    )

    handler = logging.StreamHandler(stream if stream is not None else sys.stdout)
    handler.setLevel(resolved)
    handler.setFormatter(formatter)
    # Tag it so a later force=True can replace this handler without touching
    # handlers owned by the caller.
    handler._op1_console = True  # type: ignore[attr-defined]

    root.setLevel(resolved)
    root.addHandler(handler)
    root._op1_configured = True  # type: ignore[attr-defined]

    return root


@contextmanager
def timed(
    name: str,
    *,
    logger: logging.Logger | None = None,
    level: int = logging.INFO,
    show_start: bool = False,
) -> Iterator[None]:
    """Log how long a block took, as ``"<name> done in 1.234s"``.

    Adapted from Qlib's ``TimeInspector.logt``. We had no per-model timing at
    all: the stage runner logs elapsed time per sub-stage, but nothing measured
    an individual model fit, which is why the Kaggle model probe had to hardcode
    its own per-model seconds.

    **Status: 0 real callers (ledger R162).** The only two textual matches in the
    tree are docstring examples (here and `model_run_log.py:29`); an AST scan finds
    no call. The round-3 plan lists this as "exists but is barely used" (item S4) --
    measured, it is not used at all. Wiring it to the sub-stages is S4's job and
    changes what `model_runs.jsonl` records, so it is a plan item (rules 6-8), not a
    cleanup. Verified working, including on the failure path, which is its point.

    Measured on exit whether the block succeeded or raised, so a failing model
    still reports its cost -- the failure path is exactly when timing matters.

    Example
    -------
    >>> with timed("fit_ets", logger=logger):
    ...     result = fit_ets(series)
    09:14:02 | INFO    | operator1.models.forecasting | fit_ets done in 0.412s
    """
    log = logger or logging.getLogger(__name__)
    if show_start:
        log.log(level, "%s begin", name)
    started = time.perf_counter()
    try:
        yield
    finally:
        log.log(level, "%s done in %.3fs", name, time.perf_counter() - started)


@contextmanager
def log_level(level: int | str, *, logger: logging.Logger | None = None) -> Iterator[None]:
    """Temporarily override the log level for the block, restoring it after.

    Adapted from Qlib's ``set_global_logger_level_cm``. Without this, changing
    verbosity for one section means editing ``global_config.yml`` and restarting
    -- which is why debugging a single noisy model meant a full run.

    **Status: 0 references of any kind (ledger R162).** An AST scan of `operator1/`,
    the four entry points, `tests/` and `scripts/` finds no call; the five textual
    `log_level` hits in the tree are the CONFIG KEY in `global_config.yml` or this
    module's own docstrings. Verified correct by execution: the level is restored on
    normal exit AND on exception. (R107's list said this one had "real production
    references" -- it does not; R162 corrects that.)

    Applies to the logger's own level and to the console handler
    :func:`setup_logging` installed, so it takes effect even when the root
    logger would otherwise filter the record first. Restores both on exit,
    including on exception.
    """
    root = logging.getLogger()
    target = logger or root
    handlers = [h for h in root.handlers if getattr(h, "_op1_console", False)] or list(
        root.handlers
    )

    if isinstance(level, str):
        resolved = logging.getLevelName(level.strip().upper())
        resolved = resolved if isinstance(resolved, int) else logging.INFO
    else:
        resolved = level

    previous_own = target.level
    previous_handlers = [(h, h.level) for h in handlers]
    try:
        target.setLevel(resolved)
        for h in handlers:
            h.setLevel(resolved)
        yield
    finally:
        target.setLevel(previous_own)
        for h, prev in previous_handlers:
            h.setLevel(prev)


class _PatternFilter(logging.Filter):
    """Drop records whose message matches any of the compiled patterns.

    Adapted from Qlib's ``LogFilter``. A filter is the right mechanism rather
    than a level change: these messages are useful elsewhere, just not in the
    block that is being debugged.
    """

    def __init__(self, patterns: list[re.Pattern[str]]) -> None:
        super().__init__()
        self._patterns = patterns

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not any(pattern.search(message) for pattern in self._patterns)


@contextmanager
def suppress(
    pattern: str | Sequence[str],
    *,
    logger: logging.Logger | None = None,
) -> Iterator[None]:
    """Temporarily drop log records whose message matches *pattern*.

    Adapted from Qlib's ``LogFilter``. The point is per-section quiet without
    editing call sites: to debug one noisy model you currently have to raise the
    global level and lose everything else, or comment out ``logger.info`` lines
    and remember to restore them.

        with suppress(r"^HMM fit:"):
            run_regime_detection(cache)

    Patterns are :mod:`re` patterns matched with ``search``, so an unanchored
    pattern matches anywhere in the message. Restores the previous filter list on
    exit, including on exception.
    """
    raw = [pattern] if isinstance(pattern, str) else list(pattern)
    compiled = [re.compile(p) for p in raw]

    target = logger or logging.getLogger()
    # Apply the filter to EVERY root handler, plus the named logger.
    #
    # The previous expression was
    #     [h for h in root.handlers if h._op1_console] or list(root.handlers)
    # whose `or` is the bug: once ANY console handler existed it filtered only those, leaving
    # every other root handler unfiltered forever. Measured: after `main`'s import-time
    # `_setup_logging()` added FileHandler + ProgressHandler, a suppressed record still reached
    # them -- `noisy: x` appeared in a root handler that `suppress()` had never touched. The
    # same applies to a handler added by a test (pytest's caplog), which is why
    # test_suppress_drops_matching_records passed in isolation and failed in CI: CI's collection
    # order had already imported `main`.
    #
    # `_op1_console` is kept for the ordering hint below only; it no longer decides *whether* a
    # handler is filtered.
    root = logging.getLogger()
    handlers = list(root.handlers)
    targets = [target, *handlers]

    installed: list[tuple[logging.Filter, Any]] = []
    try:
        for sink in targets:
            flt = _PatternFilter(compiled)
            sink.addFilter(flt)
            installed.append((flt, sink))
        yield
    finally:
        for flt, sink in installed:
            # A handler may have been torn down while the block ran; removing a
            # filter from a dead handler must not mask the block's own outcome.
            with contextlib.suppress(Exception):
                sink.removeFilter(flt)


def install_traceback_hook() -> None:
    """Log uncaught exceptions through the logging system. **No entry point calls this.**

    Ledger R162: this docstring used to end "Entry points call it explicitly", and
    that is false -- an AST scan of `operator1/`, `main.py`, `dashboard.py`,
    `backtest_runner.py`, `run.py`, `tests/` and `scripts/` finds **0 callers**.

    Ledger R129 measured WHY installing it would not have fixed the problem it was
    written for: it fires at interpreter exit, while `finalize_log()` runs in the
    driver's `finally` and closes the markdown fence first, so a stack logged here
    would land *outside* the fenced block. The crash traceback was instead logged
    with `exc_info=` inside the handler, which is the only placement that lands it
    inside the block (measured 0 -> 1 `Traceback` in `cache/pipeline_run.md`).

    Kept because it is correct and separate from :func:`setup_logging` by design, so
    a library import never changes interpreter-level behaviour. Calling it remains a
    deliberate decision for an entry point, and none has taken it.
    """
    previous = sys.excepthook

    def _hook(exc_type, exc_value, exc_tb):  # type: ignore[no-untyped-def]
        if issubclass(exc_type, KeyboardInterrupt):
            previous(exc_type, exc_value, exc_tb)
            return
        logging.getLogger("operator1").critical(
            "Uncaught exception", exc_info=(exc_type, exc_value, exc_tb)
        )
        previous(exc_type, exc_value, exc_tb)

    sys.excepthook = _hook
